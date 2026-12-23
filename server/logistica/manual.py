# Copyright (C) 2026 phaedra042
# SPDX-License-Identifier: GPL-3.0-or-later
"""Turns by hand. A folder of disks:

    order-morgan.d64    the player's own disk, orders sealed
    report-morgan.d64   what he gets back

The disks carry words in and out. The world itself is only ever in the
database. Who sent an order is settled by its seal, not by the file's name.
"""
import json
import re
from pathlib import Path
from . import cipher, disks, players, wire as W
from .engine import World


def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "nobody"


def tag(db, w):
    """The player's part of a file name. Living namesakes get their number too."""
    t = slug(w["name"])
    twins = [r for r in db.execute("SELECT id, name FROM warlord WHERE alive AND id<>%s", (w["id"],)).fetchall() if slug(r["name"]) == t]
    return f"{t}-{w['id']}" if twins or not w["alive"] else t


def read_disk(db, path):
    """Returns (warlord, seq, orders or None if they were done already)."""
    data = path.read_bytes()
    for env in cipher.dearmour(disks.outbox(data)):
        kind, wid = cipher.peek(env)
        w = db.execute("SELECT * FROM warlord WHERE id=%s AND alive", (wid,)).fetchone()
        if not w:
            raise cipher.Garbled(f"there is no living warlord {wid}")
        if kind != cipher.ORDERS:
            break
        seq, orders = W.unpack_orders(cipher.unseal(bytes(w["key"]), env))
        done = db.execute("SELECT 1 FROM orders WHERE warlord=%s AND seq=%s", (wid, seq)).fetchone()
        return w, seq, None if done else orders
    raise cipher.Garbled("there are no orders in its OUTBOX")


def check(db, folder):
    """Read every order disk. Returns ([(path, warlord, seq, orders)], [(path, complaint)])."""
    good, bad = [], []
    for path in sorted(Path(folder).iterdir()):
        if not re.fullmatch(r"orders?\b.*\.d64", path.name, re.I) or not path.is_file():
            continue
        try:
            w, seq, orders = read_disk(db, path)
            twin = next((p for p, x, s, _ in good if (x["id"], s) == (w["id"], seq)), None)
            if twin:
                raise cipher.Garbled(f"it holds the same orders as {twin.name}")
            good.append((path, w, seq, orders))
        except (cipher.Garbled, W.BadOrder) as e:
            bad.append((path, str(e)))
    return good, bad


def run(db, folder, days=1):
    """Carry out the folder's orders and pass the time, inside one transaction.
    Returns (day, the disks read). The caller commits, then writes the files."""
    good, _ = check(db, folder)
    db.execute("SELECT pg_advisory_xact_lock(1945)")
    world = World(db)
    for _path, w, seq, orders in good:
        if orders is not None:
            db.execute("INSERT INTO orders (warlord, seq, body) VALUES (%s,%s,%s)", (w["id"], seq, json.dumps(orders)))
            db.execute("UPDATE warlord SET confirmed=true, last_seq=greatest(last_seq,%s), last_order_day=%s WHERE id=%s", (seq, world.day, w["id"]))
    for _ in range(days):
        world.turn()
    for w in world.q("SELECT * FROM warlord WHERE alive OR id IN (SELECT warlord FROM report WHERE delivered IS NOT NULL AND NOT mailed) "
                     "ORDER BY id"):
        world.satchels(w)               # packed and kept, but not posted
    return world.day, good


def write_reports(db, folder, archive=None, read=()):
    """report-player.d64 for everybody alive, and for the freshly dead. With an
    archive folder, a copy goes there and so do the order disks just used."""
    n = 0
    for w in db.execute("SELECT * FROM warlord w WHERE alive OR EXISTS (SELECT 1 FROM payload WHERE warlord=w.id AND day="
                        "(SELECT v::int FROM meta WHERE k='day')) ORDER BY id").fetchall():
        span = disks.due(db, w)
        if span:
            data, name = disks.make(db, w, *span), f"report-{tag(db, w)}.d64"
            players.write(Path(folder) / name, data)
            if archive:
                players.write(Path(archive) / name, data)
            n += 1
    for path, *_ in read:
        path.replace(Path(archive) / path.name)
    return n
