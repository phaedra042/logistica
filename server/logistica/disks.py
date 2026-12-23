# Copyright (C) 2026 phaedra042
# SPDX-License-Identifier: GPL-3.0-or-later
"""What goes between the server and a player: a .d64 disk, both ways.

  the first disk   the game, CODEBOOK and INBOX. LOAD"*",8 and RUN.
  a report disk    INBOX
  an order disk    the player's own disk, with the OUTBOX his machine wrote

Text on a disk is PETSCII. Everything the server writes there is in capitals
and digits, which PETSCII and ASCII share, with a carriage return ending each
line. What comes back is read whichever way it was saved.
"""
from pathlib import Path
from . import cipher
from .d64 import D64

GAME = Path(__file__).resolve().parents[2] / "build/logistica.d64"
SIZES = (174848, 175531, 196608, 197376)        # 35 or 40 tracks, with or without error bytes
ROOM = 380 * 254                                # for INBOX, beside the game and a campaign
CATCH_UP = 8                                    # satchels repeated for somebody who may have missed a disk


def to_petscii(text):
    return bytes(13 if c == "\n" else ord(c) for c in text.upper() if c == "\n" or " " <= c <= "Z")


def from_petscii(data):
    """Capitals whether the file holds PETSCII, shifted PETSCII or ASCII."""
    out = []
    for c in data:
        if 0x61 <= c <= 0x7A:
            c -= 0x20
        elif 0xC1 <= c <= 0xDA:
            c -= 0x80
        elif c == 0xA0:
            c = 0x20
        out.append("\n" if c in (10, 13) else chr(c) if 0x20 <= c <= 0x5F else " ")
    return "".join(out)


def looks_like(name, data):
    return (name or "").lower().endswith(".d64") or len(data) in SIZES


def outbox(data):
    """The coded orders on a player's disk, as text."""
    try:
        got = D64(data[:174848]).read("OUTBOX")
    except (ValueError, IndexError) as e:
        raise cipher.Garbled(f"that disk cannot be read ({e})")
    if not got:
        raise cipher.Garbled("there is no OUTBOX on that disk. Write your orders, then press S to seal them")
    return from_petscii(got)


def _mark(n):
    """A different disk ID every time: a 1541 tells disks apart by nothing else."""
    a = "ABCDEFGHJKLMNPQRSTUVWXYZ0123456789"
    return a[n // len(a) % len(a)] + a[n % len(a)]


def make(db, w, first, last, starter=False):
    """A disk holding satchels first..last. starter: with the game and the codebook."""
    rows = db.execute("SELECT * FROM payload WHERE warlord=%s AND serial BETWEEN %s AND %s ORDER BY serial", (w["id"], first, last)).fetchall()
    texts, size = [], 0
    for r in reversed(rows):                    # if they will not all fit, the oldest go
        t = to_petscii(cipher.wrap(w, r["plain"]))
        size += len(t)
        if size > ROOM:
            break
        texts.insert(0, t)
    day = rows[-1]["day"] if rows else 0
    d = D64(name=f"LU {w['name']}"[:16] if starter else f"REPORTS DAY {day}", did=_mark(w["id"] * 37 + last * 5 + starter))
    if starter:
        if not GAME.exists():
            raise FileNotFoundError(f"{GAME} is missing: run make")
        d.write("LOGISTICA", D64(GAME.read_bytes()).read("LOGISTICA"), "prg")
        d.write("CODEBOOK", to_petscii(cipher.codebook(w["id"], bytes(w["key"])) + "\n"))
    if texts:
        d.write("INBOX", b"".join(texts))
    return bytes(d.d)


def due(db, w):
    """(first, last, starter): what to put on the disk he should get now. The
    very first carries the game. Later ones repeat what he may not have seen."""
    rows = db.execute("SELECT serial, day FROM payload WHERE warlord=%s ORDER BY serial DESC", (w["id"],)).fetchall()
    if not rows:
        return None
    last, today = rows[0]["serial"], rows[0]["day"]
    if rows[-1]["day"] == today:
        return rows[-1]["serial"], last, True
    new = [r["serial"] for r in rows if r["day"] == today]
    old = [r["serial"] for r in rows if w["last_order_day"] < r["day"] < today][:CATCH_UP]
    return min(new + old), last, False
