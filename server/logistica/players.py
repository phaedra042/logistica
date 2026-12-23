"""The umpire's hand on the player list, and on what each of them is sent."""
import os
import re
import secrets
import sys
from pathlib import Path
from . import cipher, mail
from .engine import World

ROOT = Path(__file__).resolve().parents[2]
DISK_ROOM = 50 * 254            # as much INBOX as a disk will take beside a campaign


class No(Exception):
    """The answer to give the umpire."""


def get(db, who):
    """By number, or by name if only one living warlord has it."""
    rows = db.execute("SELECT * FROM warlord WHERE id=%s", (int(who),)).fetchall() if who.isdigit() else \
        db.execute("SELECT * FROM warlord WHERE name=%s ORDER BY alive DESC, id DESC", (who.upper(),)).fetchall()
    living = [r for r in rows if r["alive"]]
    if len(living) > 1:
        raise No(f"{who} could be " + ", ".join(str(r["id"]) for r in living) + "; use the number")
    if not rows:
        raise No(f"there is no player {who}")
    return (living or rows)[0]


def check_email(db, email):
    if not re.fullmatch(r"[^@\s,<>]{1,64}@[^@\s,<>]{1,190}", email):
        raise No(f"{email} is not an email address")
    if db.execute("SELECT 1 FROM warlord WHERE lower(email)=lower(%s) AND alive", (email,)).fetchone():
        raise No(f"{email} already has a living warlord")


def add(db, name, email=None, near=None):
    if email:
        check_email(db, email)
    world = World(db)
    w = world.enrol(name, email, near)
    db.execute("UPDATE warlord SET confirmed=true WHERE id=%s", (w["id"],))     # the umpire vouches for him
    w["confirmed"] = True
    if email:
        mail.commission(db, world, w)
    mail.send_satchels(db, world, w)
    return w


def codebook(w):
    return cipher.codebook(w["id"], bytes(w["key"]))


def rekey(db, w):
    """A new codebook. The old one opens nothing from now on."""
    if not w["alive"]:
        raise No(f"{w['name']} is dead")
    key = (w["id"] & 0xFFFF).to_bytes(2, "little") + secrets.token_bytes(14)
    db.execute("UPDATE warlord SET key=%s WHERE id=%s", (key, w["id"]))
    w = dict(w, key=key)
    if w["email"]:
        mail.commission(db, World(db), w)
    return w


def set_email(db, w, email):
    check_email(db, email)
    db.execute("UPDATE warlord SET email=%s WHERE id=%s", (email, w["id"]))


def remove(db, w):
    if not w["alive"]:
        raise No(f"{w['name']} is already dead")
    world = World(db)
    db.execute("UPDATE place SET owner=NULL WHERE owner=%s", (w["id"],))
    world.finish(w["id"], f"Day {world.day}. The umpire has closed your account.")
    mail.send_satchels(db, world, world.warlord(w["id"]))


# --- payloads ------------------------------------------------------------

def payload(db, w, since=None):
    """[(serial, day, sealed text)]: the latest turn's, or everything from a day on."""
    if since is None:
        since = db.execute("SELECT max(day) d FROM payload WHERE warlord=%s", (w["id"],)).fetchone()["d"] or 0
    return [(r["serial"], r["day"], cipher.wrap(w, r["plain"])) for r in db.execute(
        "SELECT * FROM payload WHERE warlord=%s AND day>=%s ORDER BY serial", (w["id"], since)).fetchall()]


def write(path, data):
    """All of the file or none of it."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def write_turn(db, folder, day):
    """One file per player for a turn just run: DIR/turn-00078/0001-MORGAN.txt"""
    n = 0
    for w in db.execute("SELECT * FROM warlord WHERE id IN (SELECT warlord FROM payload WHERE day=%s) ORDER BY id", (day,)).fetchall():
        name = re.sub(r"[^A-Z0-9]+", "-", w["name"]).strip("-")
        write(Path(folder) / f"turn-{day:05d}" / f"{w['id']:04d}-{name}.txt", "".join(t for *_, t in payload(db, w, day)).encode())
        n += 1
    return n


def to_disk(texts, disk, fresh=False):
    """Put satchels on a .d64 as INBOX. fresh: start from a clean game disk."""
    sys.path.insert(0, str(ROOT / "tools"))
    from d64 import D64
    disk, game = Path(disk), ROOT / "build/logistica.d64"
    if fresh and disk.exists():
        raise No(f"{disk} exists; not writing over it")
    if fresh and not game.exists():
        raise No("there is no game disk yet: run make")
    if not fresh and not disk.exists():
        raise No(f"there is no disk {disk}")
    data = "".join(texts).replace("\n", "\r").encode()
    if len(data) > DISK_ROOM:
        raise No("that is more than one disk holds. Use --since to take it in parts, oldest first")
    d = D64((game if fresh else disk).read_bytes())
    d.write("INBOX", data)
    write(disk, bytes(d.d))
