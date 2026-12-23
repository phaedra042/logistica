#!/usr/bin/env python3
"""Carries satchels between a C64 disk and your email.

  postman.py DISK outbox            print the coded orders, to paste in an email
  postman.py DISK inbox [FILE]      put emailed satchels on the disk (FILE or stdin)
  postman.py DISK sync              do both over SMTP and IMAP

DISK is a .d64 image, or a folder an emulator or SD2IEC uses as drive 8.
Do not write to a .d64 while an emulator has it attached.

For sync, set:
  LU_SERVER  the game server's address      LU_FROM  your address
  LU_SMTP    smtps://user:pass@host         LU_IMAP  imaps://user:pass@host/INBOX
Only mail from LU_SERVER is read, and it is left unread for you to delete.
"""
import email
import email.policy
import hashlib
import imaplib
import os
import re
import smtplib
import ssl
import sys
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import unquote, urlparse
from d64 import D64

BLOCK = re.compile(r"\+\+\+ LOGISTICA ULTIMA.*?\+\+\+ ENDS", re.S | re.I)
MOST = 50 * 254                 # leave room on the disk for the campaign


class Disk:
    def __init__(self, path):
        self.p = Path(path)
        if not self.p.exists():
            sys.exit(f"no disk or folder at {path}")

    def _file(self, name):          # emulators differ about case and .seq
        names = {name, f"{name}.SEQ"}
        return next((f for f in self.p.iterdir() if f.name.upper() in names), None)

    def read(self, name):
        if self.p.is_dir():
            f = self._file(name)
            return f and f.read_bytes()
        return D64(self.p.read_bytes()).read(name)

    def write(self, name, data):
        if self.p.is_dir():
            (self._file(name) or self.p / name.lower()).write_bytes(data)
        else:
            d = D64(self.p.read_bytes())
            d.write(name, data)
            tmp = self.p.with_suffix(".tmp")
            tmp.write_bytes(d.d)
            tmp.replace(self.p)


def outbox(disk):
    b = disk.read("OUTBOX")
    return b and b.decode("latin-1").replace("\r", "\n")


def inbox(disk, texts):
    """Write the satchels, dropping quote marks and anything that is not code."""
    blocks = []
    for t in texts:
        for b in BLOCK.findall(t.replace("\r", "")):
            blocks.append("\r".join(ln.strip("> \t").upper() for ln in b.split("\n") if ln.strip("> \t")) + "\r")
    blocks = list(dict.fromkeys(blocks))
    while sum(map(len, blocks)) > MOST:
        print("too much for one disk: leaving the oldest satchel off", file=sys.stderr)
        blocks.pop(0)
    if blocks:
        disk.write("INBOX", "".join(blocks).encode())
    return len(blocks)


def need(v):
    return os.environ.get(v) or sys.exit(f"set {v} first\n{__doc__}")


def sync(disk):
    server, me, ctx = need("LU_SERVER"), need("LU_FROM"), ssl.create_default_context()
    code = outbox(disk)
    if code:
        mark = Path(f"{disk.p}.sent")
        h = hashlib.sha256(code.encode()).hexdigest()
        if mark.exists() and mark.read_text() == h:
            print("orders: already sent")
        else:
            u = urlparse(need("LU_SMTP"))
            m = EmailMessage()
            m["From"], m["To"], m["Subject"] = me, server, "Orders"
            m.set_content(code)
            s = smtplib.SMTP_SSL(u.hostname, u.port or 465, context=ctx) if u.scheme == "smtps" else \
                smtplib.SMTP(u.hostname, u.port or 587)
            with s:
                if u.scheme != "smtps":
                    s.starttls(context=ctx)
                if u.username:
                    s.login(unquote(u.username), unquote(u.password))
                s.send_message(m)
            mark.write_text(h)
            print("orders: sent")
    u = urlparse(need("LU_IMAP"))
    texts = []
    with imaplib.IMAP4_SSL(u.hostname, u.port or 993, ssl_context=ctx) as im:
        im.login(unquote(u.username), unquote(u.password))
        im.select(u.path.strip("/") or "INBOX", readonly=True)
        ids = im.search(None, "FROM", f'"{server}"')[1][0].split()[-20:]
        for n in ids:
            msg = email.message_from_bytes(im.fetch(n, "(BODY.PEEK[])")[1][0][1], policy=email.policy.default)
            part = msg.get_body(("plain",))
            if part:
                texts.append(part.get_content())
    # the C64 skips satchels it has read; no need to work that out here
    print("satchels on disk:", inbox(disk, texts))


if __name__ == "__main__":
    if len(sys.argv) < 3 or sys.argv[2] not in ("outbox", "inbox", "sync"):
        sys.exit(__doc__)
    d = Disk(sys.argv[1])
    if sys.argv[2] == "outbox":
        print(outbox(d) or "no orders on this disk")
    elif sys.argv[2] == "inbox":
        text = Path(sys.argv[3]).read_text() if len(sys.argv) > 3 else sys.stdin.read()
        print("satchels on disk:", inbox(d, [text]))
    else:
        sync(d)
