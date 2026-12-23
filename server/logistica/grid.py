# Copyright (C) 2026 phaedra042
# SPDX-License-Identifier: GPL-3.0-or-later
"""The world grid.

One cell is one day's walk (about 30 km) and it is that size everywhere on
Earth. The globe is cut into 33 bands of latitude, 20 cells tall. Each band is
a ring of map sheets, 40 cells wide, and there are fewer sheets in the ring
the nearer it is to a pole.

    cell id  = sheet * 800 + y * 40 + x          (fits in 20 bits)
    map ref  = "SSS-XXYY"   e.g. 231-0714

Cell ids and map refs are for the server and the umpire. They must never
reach a player: finding out where things are is the game.
"""
import math

BANDS, SHEET_W, SHEET_H = 33, 40, 20
ROWS = BANDS * SHEET_H
SHEET_CELLS = SHEET_W * SHEET_H
EQUATOR_CELLS = 1333
EARTH_KM = 40030.0

NSHEETS = [max(1, round(EQUATOR_CELLS *
                        math.cos(math.radians(90 - (b + .5) * 180 / BANDS)) / SHEET_W))
           for b in range(BANDS)]
FIRST = [sum(NSHEETS[:b]) for b in range(BANDS)]
SHEETS = sum(NSHEETS)
NCELLS = SHEETS * SHEET_CELLS
COLS = [n * SHEET_W for n in NSHEETS]
BAND_OF_SHEET = [b for b in range(BANDS) for _ in range(NSHEETS[b])]


def rowcol(cell):
    sheet, r = divmod(cell, SHEET_CELLS)
    y, x = divmod(r, SHEET_W)
    b = BAND_OF_SHEET[sheet]
    return b * SHEET_H + y, (sheet - FIRST[b]) * SHEET_W + x


def cell_at(row, col):
    b, y = divmod(row, SHEET_H)
    s, x = divmod(col % COLS[b], SHEET_W)
    return (FIRST[b] + s) * SHEET_CELLS + y * SHEET_W + x


def latlon(cell):
    r, c = rowcol(cell)
    return 90 - (r + .5) * 180 / ROWS, (c + .5) * 360 / COLS[r // SHEET_H] - 180


def from_latlon(lat, lon):
    r = min(ROWS - 1, max(0, int((90 - lat) * ROWS / 180)))
    n = COLS[r // SHEET_H]
    return cell_at(r, int(((lon + 180) % 360) * n / 360))


def neighbours(cell):
    """Yield (cell, is_diagonal). Correct across sheet, band and date line."""
    r, c = rowcol(cell)
    n = COLS[r // SHEET_H]
    yield cell_at(r, c - 1), False
    yield cell_at(r, c + 1), False
    for r2 in (r - 1, r + 1):
        if 0 <= r2 < ROWS:
            c2 = c if COLS[r2 // SHEET_H] == n else \
                int((c + .5) * COLS[r2 // SHEET_H] / n)
            yield cell_at(r2, c2 - 1), True
            yield cell_at(r2, c2), False
            yield cell_at(r2, c2 + 1), True


def km(a, b):
    la, lo = latlon(a)
    lb, lp = latlon(b)
    p, q = math.radians(la), math.radians(lb)
    h = math.sin((q - p) / 2) ** 2 + \
        math.cos(p) * math.cos(q) * math.sin(math.radians(lp - lo) / 2) ** 2
    return EARTH_KM / math.pi * math.asin(min(1, math.sqrt(h)))


def days(a, b):
    """Days' walk as the crow flies."""
    return km(a, b) * ROWS / (EARTH_KM / 2)


def ref(cell):
    s, r = divmod(cell, SHEET_CELLS)
    return f"{s:03d}-{r % SHEET_W:02d}{r // SHEET_W:02d}"


COMPASS = ["NORTH", "NORTH-EAST", "EAST", "SOUTH-EAST", "SOUTH", "SOUTH-WEST", "WEST", "NORTH-WEST"]


def bearing(a, b):
    """Compass index 0-7 of b seen from a."""
    la, lo = latlon(a)
    lb, lp = latlon(b)
    dx = ((lp - lo + 180) % 360 - 180) * math.cos(math.radians((la + lb) / 2))
    return round(math.atan2(dx, lb - la) / (math.pi / 4)) % 8


def march(cell, compass, n):
    """The n cells met walking one way by compass, not counting the start."""
    la, lo = latlon(cell)
    step, t = 180 / ROWS, compass * math.pi / 4
    out = []
    while len(out) < n:
        la += math.cos(t) * step
        if abs(la) > 89:
            break
        lo += math.sin(t) * step / math.cos(math.radians(la))
        c = from_latlon(la, lo)
        if c != (out[-1] if out else cell):
            out.append(c)
    return out
