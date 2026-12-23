# Copyright (C) 2026 phaedra042
# SPDX-License-Identifier: GPL-3.0-or-later
"""Connecting, and making a new world."""
import csv
import json
import math
import os
import random
from pathlib import Path
import numpy as np
import psycopg
from psycopg.rows import dict_row
from . import grid as g, rules as R
from .path import landmasses, neighbour_table

HERE = Path(__file__).resolve().parent
DATA = HERE.parents[1] / "data"


def connect(dsn=None):
    return psycopg.connect(dsn or os.environ.get("LOGISTICA_DB", "dbname=logistica"), row_factory=dict_row)


def create_world(db, seed=None):
    seed = seed if seed is not None else random.SystemRandom().randrange(2 ** 31)
    rng = random.Random(seed)
    w = np.load(DATA / "world.npz")
    terr, mass = w["terrain"], w["landmass"]
    with db.cursor() as cur:
        cur.execute((HERE / "schema.sql").read_text())
        cur.executemany("INSERT INTO meta VALUES (%s,%s)",
                        [("day", str(R.FIRST_DAY)), ("seed", str(seed))])
        cur.executemany("INSERT INTO terrain VALUES (%s,%s,%s,%s,%s,%s,%s)",
                        [(i, *t) for i, t in enumerate(R.TERRAIN)])
        with cur.copy("COPY cell FROM STDIN") as cp:
            for c in np.flatnonzero(terr).tolist():
                la, lo = g.latlon(c)
                cp.write_row((c, int(terr[c]), int(mass[c]), round(la, 3), round(lo, 3)))
        rows = list(csv.DictReader(open(DATA / "places.csv")))
        guns = {r["country"]: (float(r["per100"]), int(r["make"])) for r in csv.DictReader(open(DATA / "guns.csv"))}
        cur.executemany("INSERT INTO ruin VALUES (%s,%s,%s,%s)",
                        [(int(r["cell"]), r["name"], *guns[r["country"]]) for r in rows if r["kind"] == "glass"])
        rows = [r for r in rows if r["kind"] == "town"]
        with cur.copy("COPY place (id,name,kind,pop,food,scrap,arms,horses,walls,guard,ruin,per100,make,gear) FROM STDIN") as cp:
            for r in rows:
                pop = int(rng.uniform(60, 160) + 55 * max(0, math.log10(int(r["oldpop"]) + 1) - 2))
                cp.write_row((int(r["cell"]), r["name"], "town", pop, pop * rng.randint(15, 50),
                              rng.randint(0, 40), int(pop * rng.uniform(.03, .1)), rng.choice([0, 0, 2, 4, 9]),
                              rng.choice([0, 0, 0, 1, 1, 2]), 0, int(100 + int(r["oldpop"]) ** .5),
                              *guns[r["country"]], json.dumps(seed_guns(rng, pop, *guns[r["country"]]))))
        cur.executemany("INSERT INTO ship (id,name,cell) VALUES (%s,%s,%s)", seed_ships(rng, terr, rows))
    db.commit()
    return seed


def seed_guns(rng, people, per100, make):
    """What is left of what that country has today."""
    n = people * per100 / 100 * R.OLD_WORLD_LEFT
    n = int(n) + (rng.random() < n % 1)
    return {str(make): [n, int(n * R.ROUNDS_PER_GUN * rng.uniform(.5, 1.5))]} if n else {}


def seed_ships(rng, terr, towns):
    """A few hulls that still float, likeliest in what were the bigger ports."""
    seas = landmasses((terr == R.SEA).astype(np.uint8))     # label the waters, not the land
    big = {i for i, n in enumerate(np.bincount(seas)) if i and n > 1000}
    nb = neighbour_table()
    ports = [t for t in towns if any(int(seas[c]) in big for c in nb[int(t["cell"])])]
    names = SHIP_NAMES[:]
    rng.shuffle(names)
    out = []
    while len(out) < R.SHIPS and ports:
        t = rng.choices(ports, [int(p["oldpop"]) ** .5 for p in ports])[0]
        ports.remove(t)
        out.append((len(out) + 1, names[len(out) % len(names)], int(t["cell"])))
    return out


SHIP_NAMES = """PATIENCE|SECOND WIND|MARGUERITE|OLD DEBT|TERN|HOPE OF ELIM|LUCKY JIM|SALT WIFE|PELICAN|NOVEMBER|SANTA ROSA|
KITTIWAKE|IRON MAY|LONG SUMMER|FATHOM|GOOD NEIGHBOUR|ALBACORE|ESPERANZA|THRIFT|NORTH STAR|DELILAH|SMALL MERCY|HERON|
LAST ORDERS|CORMORANT|YOUNG TOM|MERIDIAN|BLUE HERRING|ANNA LUISA|WHIMBREL|FAIR COPY|TWO BROTHERS|PLOVER|QUIET LIFE|
STORMCOCK|CHARITY|GREAT AUNT|DOLPHIN|HALF A CROWN|EVENING""".replace("\n", "").split("|")
