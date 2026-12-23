# Copyright (C) 2026 phaedra042
# SPDX-License-Identifier: GPL-3.0-or-later
"""The binary inside the envelope. See docs/PROTOCOL.md."""
import struct
from pathlib import Path
from . import rules as R

VERSION = 2
SEND, WORK, RECALL, AMBITION, SPREAD, DEAL = range(1, 7)
ACCEPT, END = 1, 2
F_HORSE, F_BOAT, F_RIDER, F_SHIP, F_LEAD = 1, 2, 4, 8, 16
PACK_SHIFT = 5                  # top three bits: days of food past two for the messenger who takes the order

PHRASES = (Path(__file__).resolve().parents[2] / "data/phrases.txt").read_text().split("\n")
PHRASES = [p for p in PHRASES if p][:128]
_BY_LEN = sorted(((p.encode(), 128 + i) for i, p in enumerate(PHRASES)), key=lambda t: -len(t[0]))


class BadOrder(ValueError):
    pass


def squeeze(text):
    b = text.encode("ascii", "replace")
    out, i = bytearray(), 0
    while i < len(b):
        for p, tok in _BY_LEN:
            if b.startswith(p, i):
                out.append(tok)
                i += len(p)
                break
        else:
            out.append(b[i] if b[i] in (10,) or 32 <= b[i] < 127 else 63)
            i += 1
    return bytes(out)


def unsqueeze(b):
    return "".join(PHRASES[c - 128] if c > 127 else chr(c) for c in b)


def u16(n):
    return struct.pack("<H", max(0, min(65535, int(n))))


def pstr(s, limit=14):
    s = s.encode("ascii", "replace")[:limit]
    return bytes([len(s)]) + s


class Reader:
    def __init__(self, b):
        self.b, self.i = b, 0

    def take(self, n):
        if self.i + n > len(self.b):
            raise BadOrder("orders end too soon")
        self.i += n
        return self.b[self.i - n:self.i]

    def num(self, n):
        return int.from_bytes(self.take(n), "little")


# --- orders: client to server ---------------------------------------------

def pack_steps(steps):
    return bytes([len(steps)]) + b"".join(bytes([v]) + u16(a) + u16(n) for v, a, n in steps)


def pack_orders(seq, orders):
    """Places are named by handle: the warlord's own number for them."""
    out = bytearray([VERSION]) + u16(seq) + bytes([len(orders)])
    for o in orders:
        op = o["op"]
        out += bytes([op, o.get("flags", 0)])
        if op == SEND:
            out += u16(o["origin"]) + u16(o["men"]) + u16(o.get("arms", 0)) + bytes([o.get("carts", 0)]) + \
                u16(o.get("cargo", 0)) + u16(o.get("guns", 0)) + u16(o.get("rounds", 0)) + bytes([o.get("make", 0)]) + pstr(o.get("text", ""), R.LETTER) + pack_steps(o["steps"])
        elif op == WORK:
            out += u16(o["origin"]) + bytes(o["work"])
        elif op == RECALL:
            out += bytes([o["num"]]) + pack_steps(o["steps"])
        elif op == AMBITION:
            out += bytes([o["kind"]]) + u16(o.get("n", 0)) + pstr(o.get("name", ""))
        elif op == DEAL:
            out += u16(o["id"]) + bytes([o["what"]])
    return bytes(out)


def unpack_orders(b):
    r = Reader(b)
    if r.num(1) != VERSION:
        raise BadOrder("orders are in an unknown form")
    seq, n = r.num(2), r.num(1)
    out = []
    for _ in range(n):
        o = dict(op=r.num(1), flags=r.num(1))
        op = o["op"]
        if op == SEND:
            o.update(origin=r.num(2), men=r.num(2), arms=r.num(2), carts=r.num(1), cargo=r.num(2),
                     guns=r.num(2), rounds=r.num(2), make=r.num(1))
            if o["make"] >= len(R.MAKES):
                raise BadOrder("no such make of gun")
            o["text"] = text(r)
            o["steps"] = steps(r)
        elif op == WORK:
            o.update(origin=r.num(2), work=list(r.take(4)))
            if sum(o["work"]) != 10:
                raise BadOrder("work shares must add up to ten")
        elif op == RECALL:
            o["num"] = r.num(1)
            o["steps"] = steps(r)
        elif op == AMBITION:
            o.update(kind=r.num(1), n=r.num(2), name=text(r))
        elif op == DEAL:
            o.update(id=r.num(2), what=r.num(1))
            if o["what"] not in (ACCEPT, END):
                raise BadOrder("accept or end?")
        elif op != SPREAD:
            raise BadOrder(f"unknown order {op}")
        out.append(o)
    return seq, out


def steps(r):
    out = [[r.num(1), r.num(2), r.num(2)] for _ in range(r.num(1))]
    if not 0 < len(out) <= R.MAX_STEPS:
        raise BadOrder(f"a slip holds 1 to {R.MAX_STEPS} steps")
    if any(not R.GO <= v <= R.FOR or v == R.HEAD and not 1 <= a <= 8 for v, a, n in out):
        raise BadOrder("a step makes no sense")
    for i, (v, a, n) in enumerate(out):
        pair = v == R.OFFER and i + 1 < len(out) and out[i + 1][0] == R.FOR or v == R.FOR and i and out[i - 1][0] == R.OFFER
        if v in (R.OFFER, R.FOR) and not (pair and good(a) and n):
            raise BadOrder("an offer is so much of this for so much of that")
    return out


def pack_good(kind, make=0, every=0):
    return kind | make << 4 | every << 8


def good(a):
    """(kind, make) or None. Guns and rounds have a make, nothing else does."""
    kind, make = a & 15, a >> 4 & 15
    if not R.FOOD <= kind <= R.ROUNDS or (kind >= R.GUNS) != (1 <= make < len(R.MAKES)):
        return None
    return kind, make


def text(r):
    return "".join(c for c in r.take(r.num(1)).decode("latin-1") if " " <= c <= "~")


# --- reports: server to client --------------------------------------------

GONE, OWN, FREE, RIVAL, DEPOT, BAND, COURIER, RUIN = range(8)


def pack_mark(m):
    return bytes([m["kind"], m.get("num", 0)]) + u16(m.get("h", 0)) + u16(m.get("day", 0)) + \
        u16(m.get("a", 0)) + u16(m.get("b", 0)) + pstr(m.get("name", ""))


def pack_report(serial, day, ack, seat, marks, texts):
    """seat: dict of the seat's books. Everything the warlord can see for free."""
    s = seat
    out = bytes([VERSION]) + u16(serial) + u16(day) + u16(ack) + u16(s["h"]) + \
        u16(s["pop"]) + u16(s["food"] / 10) + u16(s["scrap"]) + u16(s["arms"]) + \
        u16(s["horses"]) + u16(s["guard"]) + \
        bytes([s["walls"], s["work_farm"], s["work_scav"], s["work_craft"], s["work_build"], min(s["ships"], 255), len(s["gear"])]) + \
        b"".join(bytes([int(k)]) + u16(a) + u16(b) for k, (a, b) in sorted(s["gear"].items())) + \
        u16(s["renown"]) + bytes([s["rank"], s["of"], s["amb_kind"]]) + u16(s["amb_n"]) + \
        u16(s["amb_now"]) + bytes([len(marks)])
    out += b"".join(pack_mark(m) for m in marks)
    return out + bytes([len(texts)]) + b"".join(squeeze(t) + b"\0" for t in texts)


def unpack_report(b):
    """The Python twin of the C64's reader; used by tests and the test client."""
    r = Reader(b)
    r.num(1)
    d = dict(serial=r.num(2), day=r.num(2), ack=r.num(2))
    d["seat"] = dict(h=r.num(2), pop=r.num(2), food=r.num(2) * 10, scrap=r.num(2), arms=r.num(2),
                     horses=r.num(2), guard=r.num(2), walls=r.num(1), work=list(r.take(4)), ships=r.num(1),
                     gear={r.num(1): [r.num(2), r.num(2)] for _ in range(r.num(1))},
                     renown=r.num(2), rank=r.num(1), of=r.num(1), amb_kind=r.num(1),
                     amb_n=r.num(2), amb_now=r.num(2))
    d["marks"] = [dict(kind=r.num(1), num=r.num(1), h=r.num(2), day=r.num(2), a=r.num(2),
                       b=r.num(2), name=r.take(r.num(1)).decode()) for _ in range(r.num(1))]
    texts = r.b[r.i + 1:].split(b"\0")
    d["texts"] = [unsqueeze(t) for t in texts[:r.b[r.i]]]
    return d
