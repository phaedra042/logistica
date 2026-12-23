# Copyright (C) 2026 phaedra042
# SPDX-License-Identifier: GPL-3.0-or-later
"""Post in, post out. The only way in or out of the world.

LOGISTICA_IN   imaps://user:pass@host/INBOX   or  maildir:/path/to/Maildir
LOGISTICA_OUT  smtp://user:pass@host:587      or  smtps://...  or  maildir:/path
LOGISTICA_FROM the server's own address
(user and pass are percent-encoded in the URL)
"""
import email
import email.policy
import email.utils
import imaplib
import json
import mailbox
import os
import re
import smtplib
import ssl
from email.message import EmailMessage
from urllib.parse import unquote, urlparse
from . import cipher, disks, wire as W
from .engine import World

FROM = os.environ.get("LOGISTICA_FROM", "logistica@localhost")
MAX_MAIL = 1_000_000            # a disk is 240 KB once email has encoded it


def fetch(url):
    """Yield raw messages. Each is marked read only after the caller has
    finished with it, so a crash means a retry, not a lost order."""
    u = urlparse(url)
    if u.scheme == "maildir":
        box = mailbox.Maildir(u.path)
        for k in sorted(box.keys()):
            m = box.get_message(k)
            if "S" not in m.get_flags():
                yield box.get_bytes(k)
                m.add_flag("S")
                m.set_subdir("cur")
                box[k] = m
    elif u.scheme == "imaps":
        with imaplib.IMAP4_SSL(u.hostname, u.port or 993, ssl_context=ssl.create_default_context(), timeout=60) as im:
            im.login(unquote(u.username), unquote(u.password))
            im.select(u.path.strip("/") or "INBOX")
            for n in im.search(None, "UNSEEN")[1][0].split():
                yield im.fetch(n, "(BODY.PEEK[])")[1][0][1]
                im.store(n, "+FLAGS", "\\Seen")
    else:
        raise SystemExit(f"cannot read mail from {u.scheme}:")


def deliver(url, messages):
    """Send messages, yielding the index of each one as it goes."""
    u = urlparse(url)
    if u.scheme == "maildir":
        box = mailbox.Maildir(u.path)
        for i, m in enumerate(messages):
            box.add(m)
            yield i
        return
    ctx = ssl.create_default_context()
    if u.scheme == "smtps":
        s = smtplib.SMTP_SSL(u.hostname, u.port or 465, context=ctx, timeout=60)
    elif u.scheme == "smtp":
        s = smtplib.SMTP(u.hostname, u.port or 25, timeout=60)
        if u.username:
            s.starttls(context=ctx)
    else:
        raise SystemExit(f"cannot send mail by {u.scheme}:")
    with s:
        if u.username:
            s.login(unquote(u.username), unquote(u.password))
        for i, m in enumerate(messages):
            s.send_message(m)
            yield i


def post(db, to, subject, body, disk=None):
    """disk: (warlord, first, last, starter), as disks.make wants them. It is
    made when the letter goes, not kept."""
    db.execute("INSERT INTO outbox (to_addr, subject, body, disk) VALUES (%s,%s,%s,%s)", (to, subject, body, json.dumps(disk) if disk else None))


def attachment(db, disk):
    """(file name, bytes)"""
    wid, first, last, starter = disk
    w = db.execute("SELECT * FROM warlord WHERE id=%s", (wid,)).fetchone()
    name = re.sub(r"[^a-z0-9]+", "-", w["name"].lower()).strip("-")
    return f"{'logistica' if starter else 'report'}-{name}.d64", disks.make(db, w, first, last, starter)


def flush(db, url):
    rows = db.execute("SELECT * FROM outbox WHERE sent IS NULL ORDER BY id").fetchall()
    for i in deliver(url, letters(db, rows)):
        db.execute("UPDATE outbox SET sent=now() WHERE id=%s", (rows[i]["id"],))
        db.commit()
    return len(rows)


def letters(db, rows):
    for r in rows:
        m = EmailMessage(policy=email.policy.SMTP)
        m["From"], m["To"], m["Subject"] = f"Logistica Ultima <{FROM}>", r["to_addr"], r["subject"]
        m["Date"], m["Message-ID"] = email.utils.localtime(), email.utils.make_msgid(domain=FROM.split("@")[-1])
        m["Auto-Submitted"] = "auto-generated"
        m.set_content(r["body"])
        if r["disk"]:
            name, data = attachment(db, r["disk"])
            m.add_attachment(data, maintype="application", subtype="octet-stream", filename=name)
        yield m


def body_text(msg):
    part = msg.get_body(("plain", "html"))
    if part is None:
        return ""
    t = part.get_content()
    return re.sub(r"<br\s*/?>|</p>|</div>", "\n", re.sub(r"&nbsp;", " ", t)) if part.get_content_subtype() == "html" else t


def receive(db, raw):
    """Handle one message inside the caller's transaction. Returns what happened."""
    if len(raw) > MAX_MAIL:
        return "ignored: too big"
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    mid = str(msg.get("Message-ID") or hash(raw))[:300]
    if db.execute("SELECT 1 FROM inbox WHERE message_id=%s", (mid,)).fetchone():
        return "ignored: seen before"
    out = _handle(db, msg)
    db.execute("INSERT INTO inbox VALUES (%s, now(), %s)", (mid, out))
    return out


def _handle(db, msg):
    addr = email.utils.parseaddr(str(msg.get("From", "")))[1]
    if not re.fullmatch(r"[^@\s,<>]{1,64}@[^@\s,<>]{1,190}", addr) or addr.lower() == FROM.lower():
        return "ignored: no usable sender"
    if str(msg.get("Auto-Submitted", "no")).lower() != "no" or msg.get("List-Id") or \
            addr.lower().startswith(("mailer-daemon", "postmaster")):
        return "ignored: written by a machine"           # and so no mail loops
    text = body_text(msg)
    for a in msg.iter_attachments():
        data = a.get_payload(decode=True) or b""
        if disks.looks_like(a.get_filename(), data):
            return _disk(db, addr, data)
        if a.get_content_maintype() == "text" or a.get_content_type() == "application/octet-stream":
            text += "\n" + disks.from_petscii(data)            # the bare OUTBOX file will do
    if "+++" in text and "LOGISTICA" in text.upper():
        return _coded(db, addr, text)
    return _join(db, addr, str(msg.get("Subject", "")) + "\n" + text)


def _complain(db, addr, why, then="Nothing in it was carried out."):
    if db.execute("SELECT 1 FROM warlord WHERE lower(email)=lower(%s)", (addr,)).fetchone():
        # never write back to strangers about rubbish
        post(db, addr, "Your orders were not read", f"The clerk could not use what you sent: {why}.\n{then}\n")
    return f"refused: {why}"


def _disk(db, addr, data):
    try:
        out = _coded(db, addr, disks.outbox(data))
    except cipher.Garbled as e:
        return _complain(db, addr, str(e))
    if out.endswith("(already had it)"):
        _complain(db, addr, "those orders had already reached us",
                  "They were not done twice. Write new ones and press S to seal them before you send the disk.")
    return out


def _coded(db, addr, text):
    def complain(why):
        return _complain(db, addr, why)
    try:
        envs = cipher.dearmour(text)
    except cipher.Garbled as e:
        return complain(str(e))
    done = []
    for env in envs:
        try:
            kind, wid = cipher.peek(env)
            w = db.execute("SELECT * FROM warlord WHERE id=%s AND alive", (wid,)).fetchone()
            if kind != cipher.ORDERS:
                continue                                  # a quoted report of ours
            if not w:
                return complain(f"there is no warlord {wid}")
            seq, orders = W.unpack_orders(cipher.unseal(bytes(w["key"]), env))
        except (cipher.Garbled, W.BadOrder) as e:
            return complain(str(e))
        new = db.execute("INSERT INTO orders (warlord, seq, body) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id",
                         (wid, seq, json.dumps(orders))).fetchone()
        if new:
            db.execute("UPDATE warlord SET confirmed=true, last_seq=greatest(last_seq,%s), "
                       "last_order_day=(SELECT v::int FROM meta WHERE k='day') WHERE id=%s", (seq, wid))
        done.append(f"warlord {wid} orders {seq}: {len(orders)}" + ("" if new else " (already had it)"))
    return "; ".join(done) or "ignored: nothing in it for us"


def _join(db, addr, text):
    m = re.search(r"^\W*JOIN[ \t]+(.+?)(?:[ \t]+NEAR[ \t]+(.+?))?[ \t]*\r?$", text, re.I | re.M)
    if not m:
        return "ignored: neither code nor JOIN"
    if db.execute("SELECT 1 FROM warlord WHERE lower(email)=lower(%s) AND alive", (addr,)).fetchone():
        return "refused: already a warlord"               # silently; the codebook went to them once
    world = World(db)
    w = world.enrol(m[1], addr, m[2])
    send_satchels(db, world, w)
    return f"joined: {w['name']} is warlord {w['id']}"


COMMISSION = """{name},

{seat} is yours. You are warlord {wid}.

{disk}Your codebook, in case you ever need it, is

    {book}

Keep it and your disks secret. Anyone who has them can give orders in your name.

To send orders, write them, press S to seal them, and email us your disk. Your
reports come back on a disk of their own.{wait}
"""
FIRST_DISK = """The attached disk has the game on it, your codebook and your first reports. Put
it in drive 8 of a Commodore 64, or an emulator, and type

    LOAD"*",8
    RUN

This disk is yours. Play from it, and your campaign is saved on it.

"""
WAIT = """

Until your first orders arrive here you will hear nothing more from us. If you
did not ask for this, ignore it."""
REPORTS = """Day {day}. Your reports are on the attached disk.

Run the game from your own disk, press F, and put this one in when it asks.
"""


def commission(db, world, w):
    """Welcome a warlord with his first disk; or, later, just a new codebook."""
    span = disks.due(db, w)
    first = bool(span and span[2])
    post(db, w["email"], "Your commission", COMMISSION.format(
        disk=FIRST_DISK if first else "",
        name=w["name"], seat=world.name(w["seat"]), wid=w["id"], book=cipher.codebook(w["id"], bytes(w["key"])),
        wait="" if w["confirmed"] else WAIT), (w["id"], *span) if first else None)


def send_satchels(db, world, w):
    """Pack this turn's payload, and post him a disk of it if he has an address."""
    world.satchels(w)
    if not w["email"]:
        return
    first, last, starter = disks.due(db, w)
    if starter:
        commission(db, world, w)
    else:
        post(db, w["email"], f"Reports, day {world.day}", REPORTS.format(day=world.day), (w["id"], first, last, False))
