# Copyright (C) 2026 phaedra042
# SPDX-License-Identifier: GPL-3.0-or-later
"""The umpire's hand on the player list, and on what each of them is sent."""
import os
import re
import secrets
from pathlib import Path
from . import cipher, disks, mail
from .engine import World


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


# --- payloads: the disks -------------------------------------------------

def disk(db, w, everything=False):
    """(first, last, starter): his latest disk again, or a whole new start with
    the game, the codebook and every satchel so far."""
    span = disks.due(db, w)
    if not span:
        raise No("nothing has been packed for him yet")
    return (1, span[1], True) if everything else span


def write(path, data):
    """All of the file or none of it."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def write_turn(db, folder, day):
    """One disk per player for a turn just run: DIR/turn-00078/report-morgan.d64"""
    from .manual import tag
    rows = db.execute("SELECT * FROM warlord WHERE id IN (SELECT warlord FROM payload WHERE day=%s) ORDER BY id", (day,)).fetchall()
    for w in rows:
        write(Path(folder) / f"turn-{day:05d}" / f"report-{tag(db, w)}.d64", disks.make(db, w, *disks.due(db, w)))
    return len(rows)
