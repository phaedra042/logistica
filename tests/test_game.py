# Copyright (C) 2026 phaedra042
# SPDX-License-Identifier: GPL-3.0-or-later
"""Plays the game through the post, exactly as a warlord would.

Needs an EMPTY scratch database:  LOGISTICA_TEST_DB="dbname=lu_test" pytest tests
Everything in that database is destroyed.
"""
import os
import random
import re
import sys
from email.message import EmailMessage
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from logistica import cipher, disks, d64, db as D, grid as g, mail, rules as R, wire as W
from logistica.engine import World

DSN = os.environ.get("LOGISTICA_TEST_DB")
pytestmark = pytest.mark.skipif(not DSN, reason="set LOGISTICA_TEST_DB")


@pytest.fixture(scope="module")
def world_db():
    db = D.connect(DSN)
    db.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
    db.commit()
    D.create_world(db, 42)
    yield db
    db.close()


@pytest.fixture
def db(world_db):
    """Each test gets the pristine world and hands it back."""
    yield world_db
    world_db.rollback()


def order_disk(env):
    """A player's own disk, as his C64 leaves it."""
    d = d64.D64(name="MINE")
    d.write("CAMPAIGN", bytes(9000))
    d.write("OUTBOX", cipher.armour(env, "\r").encode())
    return bytes(d.d)


class Player:
    """What the C64 does, in Python."""
    n = 0

    def __init__(self, db, name, near=None):
        Player.n += 1
        self.db, self.addr, self.seq = db, f"p{Player.n}@example.org", 0
        self.marks, self.texts, self.serial = {}, [], 0
        assert "joined" in self.mail(f"JOIN {name}" + (f" NEAR {near}" if near else ""))
        letter = db.execute("SELECT * FROM outbox WHERE to_addr=%s", (self.addr,)).fetchone()
        first = d64.D64(mail.attachment(db, letter["disk"])[1])
        assert list(first.files()) == ["LOGISTICA", "CODEBOOK", "INBOX"]     # the game comes with the first disk
        code = first.read("CODEBOOK").decode().strip()
        assert code in letter["body"]
        code = code.replace("-", "")
        assert cipher.check(0, code[:26]) == code[26:]
        self.key = cipher._unb32(code[:26])
        self.wid = int.from_bytes(self.key[:2], "little")
        self.read()

    def mail(self, text, disk=None):
        m = EmailMessage()
        m["From"], m["Message-ID"] = self.addr, f"<{random.random()}@x>"
        m.set_content(text)
        if disk:
            m.add_attachment(disk, maintype="application", subtype="octet-stream", filename="MyDisk.D64")
        return mail.receive(self.db, m.as_bytes())

    def order(self, *orders):
        self.seq += 1
        env = cipher.seal(self.key, cipher.ORDERS, self.wid, W.pack_orders(self.seq, orders))
        self.last = "Dear clerk,\n" + cipher.armour(env)
        return self.mail("Here is my disk.", order_disk(env))

    def cell(self, h):
        """Tests may peek at the umpire's side. The C64 cannot."""
        r = self.db.execute("SELECT cell FROM known WHERE warlord=%s AND h=%s", (self.wid, h)).fetchone()
        return r and r["cell"]

    def h(self, cell, name="X"):
        """The player's number for a cell, as if he had been told of it."""
        World(self.db).learn(self.wid, [dict(kind=W.RUIN, cell=cell, name=name, a=0)])
        return self.db.execute("SELECT h FROM known WHERE warlord=%s AND cell=%s", (self.wid, cell)).fetchone()["h"]

    def read(self):
        for r in self.db.execute("DELETE FROM outbox WHERE to_addr=%s AND disk IS NOT NULL RETURNING *", (self.addr,)).fetchall():
            disk = d64.D64(mail.attachment(self.db, r["disk"])[1])
            for env in cipher.dearmour(disks.from_petscii(disk.read("INBOX"))):
                rep = W.unpack_report(cipher.unseal(self.key, env))
                if rep["serial"] <= self.serial:
                    continue                                    # disks repeat themselves
                assert rep["serial"] == self.serial + 1
                self.serial = rep["serial"]
                self.seat, self.day = dict(rep["seat"], id=self.cell(rep["seat"]["h"])), rep["day"]
                self.texts += rep["texts"]
                for m in rep["marks"]:
                    if m["kind"] == W.GONE:
                        self.marks.pop(m["num"], None)
                    else:
                        self.marks[m["num"] or f"h{m['h']}"] = dict(m, cell=self.cell(m["h"]))


def turn(db, *players, days=1):
    for _ in range(days):
        w = World(db)
        w.turn()
        for p in players:
            mail.send_satchels(db, w, w.warlord(p.wid))
            p.read()
    return w


def safe_roads(monkeypatch):
    monkeypatch.setattr(R, "HAZARD", [0] * 12)
    monkeypatch.setattr(World, "raiders", lambda self: None)


def slip(p, *steps, men=1, **kw):
    """slip(p, ("GO", cell), ("HEAD", "EAST", 6), "RETURN")"""
    out = []
    for st in steps:
        v, *a = (st,) if isinstance(st, str) else st
        verb = R.VERBS.index(v)
        if verb == R.GO:
            out.append((verb, p.h(a[0]), 0))
        elif verb == R.HEAD:
            out.append((verb, g.COMPASS.index(a[0]) + 1, a[1]))
        else:
            out.append((verb, 0, a[0] if a else 0))
    return dict(op=W.SEND, origin=p.seat["h"], men=men, steps=out, **kw)


def test_cipher_vector_and_tamper():
    k = bytes([0, 1, 2, 3, 8, 9, 10, 11, 16, 17, 18, 19, 24, 25, 26, 27])
    pt = (0x7475432D).to_bytes(4, "little") + (0x3B726574).to_bytes(4, "little")
    assert cipher.block(cipher.schedule(k), pt) == (0x454E028B).to_bytes(4, "little") + (0x8C6FA548).to_bytes(4, "little")
    env = cipher.seal(k, 1, 5, b"attack at dawn")
    for i in range(1, len(env)):
        bad = bytearray(env); bad[i] ^= 1
        with pytest.raises(cipher.Garbled):
            cipher.unseal(k, bytes(bad))


def test_typing_slips_are_caught():
    text = cipher.armour(cipher.seal(bytes(16), 1, 5, bytes(range(60))))
    lines = text.split("\n")
    rng, missed = random.Random(1), 0
    for _ in range(400):
        ln = list(lines[2]); i, j = rng.sample([k for k, c in enumerate(ln) if c != " "], 2)
        if ln[i] == ln[j]: continue
        ln[i], ln[j] = ln[j], ln[i]
        try:
            cipher.dearmour("\n".join([lines[0], lines[1], "".join(ln)] + lines[3:])); missed += 1
        except cipher.Garbled: pass
    assert missed <= 2          # only 0/Z slips can hide, and the seal catches those


def test_grid_round_trips():
    rng = random.Random(3)
    for c in [0, g.NCELLS - 1] + [rng.randrange(g.NCELLS) for _ in range(500)]:
        assert g.from_latlon(*g.latlon(c)) == c
    for c in [rng.randrange(g.NCELLS) for _ in range(300)]:
        assert all(g.km(c, n) < 75 for n, _ in g.neighbours(c) if 60 < c // 800 < g.SHEETS - 60)


def test_nothing_is_known_until_someone_walks_home(db, monkeypatch):
    safe_roads(monkeypatch)
    p = Player(db, "ADA", "PRAGUE")
    towns = sorted((m for m in p.marks.values() if m["kind"] == W.FREE), key=lambda m: g.days(m["cell"], p.seat["id"]))
    assert towns and all(m["a"] == 0 for m in towns)       # names from the old atlas, no news
    t = towns[0]
    p.order(slip(p, ("GO", t["cell"]), "RETURN"))
    walked = 0
    key = f"h{t['h']}"
    while p.marks[key]["a"] == 0:
        turn(db, p); walked += 1
        assert walked < 40
    assert walked >= 2 * int(g.days(t["cell"], p.seat["id"]))
    assert p.marks[key]["day"] < p.day               # and the news is already old


def test_two_days_food_is_two_days(db, monkeypatch):
    """Alone in a land with nothing to eat, a man gets about three cells."""
    safe_roads(monkeypatch)
    monkeypatch.setattr(R, "FORAGE", [0] * 12)
    p = Player(db, "BO", "PRAGUE")
    db.execute("DELETE FROM place WHERE owner IS NULL")

    t = db.execute("SELECT c.id FROM cell c, cell s WHERE s.id=%s AND c.landmass=s.landmass AND c.terrain<>11 AND "
                   "abs(c.lat-s.lat)<.3 AND c.lon-s.lon BETWEEN 4 AND 5 LIMIT 1", (p.seat["id"],)).fetchone()["id"]
    p.order(slip(p, ("GO", t), "RETURN"))
    turn(db, p, days=12)
    assert not db.execute("SELECT 1 FROM party WHERE owner=%s", (p.wid,)).fetchone()
    assert any(m["kind"] == W.BAND for m in p.marks.values())   # and nobody has told the warlord
    turn(db, p, days=60)
    assert any("No sign of" in t for t in p.texts)


def test_more_food_goes_further_but_slower(db, monkeypatch):
    safe_roads(monkeypatch)
    monkeypatch.setattr(R, "FORAGE", [0] * 12)
    p = Player(db, "BEA", "PRAGUE")
    db.execute("DELETE FROM place WHERE owner IS NULL")
    w = World(db)
    man = lambda food: w.speed(dict(men=1, carts=0, mounted=False, food=food, gear={}))
    assert man(1) == man(2) == 10 and man(4) == 9 and man(10) == 6
    p.order(slip(p, ("HEAD", "EAST", 4), "RETURN"), slip(p, ("HEAD", "EAST", 4), "RETURN", cargo=7),
            slip(p, ("HEAD", "EAST", 1), "RETURN", cargo=500))
    turn(db, p)
    assert sorted(r["food"] for r in db.execute("SELECT food FROM party WHERE owner=%s", (p.wid,)).fetchall()) == [1, 8, 9]
    assert any("all a back will bear" in t for t in p.texts)
    turn(db, p, days=20)
    print("\n".join(p.texts))
    assert sum("4 days east" in t for t in p.texts) == 1        # the one with nine days' food lived to tell it


def test_a_messenger_can_be_packed_for_the_trip(db, monkeypatch):
    safe_roads(monkeypatch)
    p = Player(db, "BUD", "PRAGUE")
    t = next(m for m in p.marks.values() if m["kind"] == W.FREE)
    db.execute("UPDATE place SET owner=%s, last_word=75 WHERE id=%s", (p.wid, t["cell"]))
    World(db).know(p.wid, "", [dict(kind=W.OWN, cell=t["cell"], day=75, name="X", a=1, b=0)])
    p.order(dict(op=W.WORK, flags=4 << W.PACK_SHIFT, origin=t["h"], work=[7, 1, 1, 1]))
    turn(db, p)
    assert db.execute("SELECT food FROM party WHERE owner=%s", (p.wid,)).fetchone()["food"] == 5


def test_depots_carry_a_messenger_further(db, monkeypatch):
    safe_roads(monkeypatch)
    monkeypatch.setattr(R, "FORAGE", [0] * 12)
    p = Player(db, "CY", "PRAGUE")
    db.execute("DELETE FROM place WHERE owner IS NULL")
    t = db.execute("SELECT c.id FROM cell c, cell s WHERE s.id=%s AND c.landmass=s.landmass AND c.terrain<>11 AND "
                   "abs(c.lat-s.lat)<.3 AND c.lon-s.lon BETWEEN 3 AND 4 LIMIT 1", (p.seat["id"],)).fetchone()["id"]
    path = World(db).paths.find(p.seat["id"], t)[:8]
    t = path[-1]                    # a week out; the last larder is one day short of it
    p.order(slip(p, ("GO", path[2]), "DROP", "RETURN", men=10, carts=10, cargo=400), slip(p, ("GO", path[4]), "DROP", "RETURN", men=10, carts=10, cargo=400),
            slip(p, ("GO", path[6]), "DROP", "RETURN", men=10, carts=10, cargo=400))
    turn(db, p, days=25)
    assert any("buried" in t for t in p.texts)
    p.order(slip(p, ("GO", t), "RETURN"))
    turn(db, p, days=45)
    assert any(x.count("march") and "Nobody lives here" in x or "It is glass" in x for x in p.texts), p.texts


def test_orders_take_time_and_distance(db, monkeypatch):
    """An order for another town is a man walking there first."""
    safe_roads(monkeypatch)
    p = Player(db, "DEE", "PRAGUE")
    t = next(m for m in p.marks.values() if m["kind"] == W.FREE)
    db.execute("UPDATE place SET owner=%s, last_word=75 WHERE id=%s", (p.wid, t["cell"]))
    order = dict(op=W.WORK, origin=t["h"], work=[1, 2, 3, 4])
    p.order(order); turn(db, p)
    assert "never been yours" in p.texts[-1]
    World(db).know(p.wid, "", [dict(kind=W.OWN, cell=t["cell"], day=75, name="X")])
    p.order(order); turn(db, p)
    get = lambda: db.execute("SELECT work_farm FROM place WHERE id=%s", (t["cell"],)).fetchone()["work_farm"]
    assert get() == 8
    turn(db, p, days=30)
    assert get() == 1 and any("sets 1 in ten" in x for x in p.texts)


def test_silence_loses_towns(db, monkeypatch):
    safe_roads(monkeypatch)
    p = Player(db, "EVE", "PRAGUE")
    t = next(m for m in p.marks.values() if m["kind"] == W.FREE)
    db.execute("UPDATE place SET owner=%s, last_word=75 WHERE id=%s", (p.wid, t["cell"]))
    turn(db, p, days=R.BREAK_AT + 25)
    assert db.execute("SELECT owner FROM place WHERE id=%s", (t["cell"],)).fetchone()["owner"] is None
    assert any("No word from you" in x for x in p.texts) and any("stopped waiting" in x for x in p.texts)


def test_war_and_the_fall_of_a_seat(db, monkeypatch):
    safe_roads(monkeypatch)
    a, b = Player(db, "FEN", "PRAGUE"), Player(db, "GUS", "PRAGUE")
    db.execute("UPDATE place SET pop=3000, arms=1500, scrap=1100, food=90000 WHERE id=%s", (a.seat["id"],))
    a.order(slip(a, ("GO", b.seat["id"]), "TALK", text="YIELD OR BURN", men=6, carts=3, cargo=120),
            slip(a, ("GO", b.seat["id"]), "STORM", men=400, arms=400, carts=250, cargo=10000))
    turn(db, a, b, days=60)
    assert any('"YIELD OR BURN"' in x for x in b.texts)
    assert any("is yours. It cost" in x for x in a.texts), a.texts
    assert any("nowhere left to run" in x for x in b.texts)
    assert "refused" in b.order(slip(b, ("GO", a.seat["id"]), "RETURN"))


def test_replays_and_forgeries(db):
    p, q = Player(db, "HAL"), Player(db, "IKE")
    assert "orders 1: 1" in p.order(dict(op=W.WORK, origin=p.seat["h"], work=[7, 1, 1, 1]))
    assert "already had it" in q.mail(p.last)              # anyone may post it; it counts once
    env = cipher.seal(q.key, cipher.ORDERS, p.wid, W.pack_orders(9, []))
    assert "refused" in q.mail(cipher.armour(env))         # q cannot sign as p
    assert "refused" in p.mail(p.last.replace(p.last.split("\n")[2][0:5], "ZZZZZ"))
    m = EmailMessage(); m["From"] = "x@y.z"; m["Auto-Submitted"] = "auto-replied"; m.set_content("JOIN BOT")
    assert "ignored" in mail.receive(db, m.as_bytes())
    m = EmailMessage(); m["From"] = "x@y.z"; m.set_content("hello there")
    assert "ignored" in mail.receive(db, m.as_bytes())


def test_long_road_ambition(db, monkeypatch):
    safe_roads(monkeypatch)
    p = Player(db, "JAN", "PRAGUE")
    t = db.execute("SELECT p.id FROM place p JOIN cell c USING (id) WHERE c.terrain=2").fetchall()
    t = min((r["id"] for r in t if g.days(r["id"], p.seat["id"]) > 7), key=lambda c: g.days(c, p.seat["id"]))
    name = db.execute("SELECT name FROM place WHERE id=%s", (t,)).fetchone()["name"]
    p.order(dict(op=W.AMBITION, kind=R.ROAD, name=name), slip(p, ("GO", t), "RETURN"), slip(p, ("GO", t), "RETURN"), slip(p, ("GO", t), "RETURN"))
    turn(db, p, days=60)
    assert p.seat["renown"] >= 35 and any("It is done" in x for x in p.texts), p.texts


def test_compound_order(db, monkeypatch):
    """Go to a town, head east, six days, return: and hear all of it."""
    safe_roads(monkeypatch)
    p = Player(db, "LEA", "PRAGUE")
    t = min((m for m in p.marks.values() if m["kind"] == W.FREE), key=lambda m: g.days(m["cell"], p.seat["id"]))
    p.order(slip(p, ("GO", t["cell"]), ("HEAD", "EAST", 6), "RETURN"))
    n = len(p.texts)
    for _ in range(70):
        turn(db, p)
        if any("6 days east" in x for x in p.texts):
            break
    print("\n".join(p.texts[n - 1:]))
    legs = [int(re.match(r"Day (\d+)", x)[1]) for x in p.texts if f"{t['name']} answers to" in x or "6 days east" in x]
    assert legs[1] - legs[0] == 6                               # six days means six days
    assert any(f"{t['name']} answers to" in x for x in p.texts) and any("6 days east" in x for x in p.texts)
    assert sum(m["kind"] == W.FREE and m["a"] > 0 for m in p.marks.values()) >= 2


def test_one_caravan_many_depots(db, monkeypatch):
    safe_roads(monkeypatch)
    p = Player(db, "MAX", "OMAHA")
    p.order(slip(p, ("HEAD", "WEST", 3), ("DROP", 60), ("HEAD", "WEST", 3), ("DROP", 60), "RETURN", men=10, carts=10, cargo=400))
    turn(db, p, days=30)
    assert sum(m["kind"] == W.DEPOT and m["a"] == 60 for m in p.marks.values()) == 2, p.texts


def test_no_position_ever_leaks(db, monkeypatch):
    """No coordinate, map reference or cell number may leave the server."""
    p = Player(db, "KIT", "PRAGUE")
    raw = []
    real = W.unpack_report
    monkeypatch.setattr(W, "unpack_report", lambda b: raw.append(b) or real(b))
    p.order(slip(p, ("HEAD", "NORTH", 6), "RETURN"), slip(p, ("HEAD", "EAST", 6), "DROP", men=12, carts=6, cargo=200),
            slip(p, ("HEAD", "SOUTH", 6), ("HOLD", 2), men=12), slip(p, ("HEAD", "WEST", 6), ("DIG", 2), men=12),
            slip(p, ("HEAD", "SOUTH-WEST", 6), "SETTLE", men=50, text="NEW HOPE"))
    turn(db, p, days=40)
    print("\n".join(p.texts))
    assert len(p.texts) > 8 and not any(re.search(r"\d{3}-\d{4}|\bmap\b", t) for t in p.texts)
    cells = {c["cell"] for c in db.execute("SELECT cell FROM known WHERE warlord=%s", (p.wid,)).fetchall()}
    assert len(cells) > 4
    for b in raw:
        for m in real(b)["marks"]:
            assert m["h"] < 300
        assert not any(c.to_bytes(3, "little") in b for c in cells)


def test_dead_reckoning_stops_at_the_sea(db, monkeypatch):
    safe_roads(monkeypatch)
    p = Player(db, "LOU", "LISBON")
    p.order(*[slip(p, ("HEAD", "WEST", 30), "RETURN")] * 4)      # four, because some starve
    turn(db, p, days=60)
    assert any("Water stopped us" in t and "Water to the" in t or "Nobody left" in t for t in p.texts), p.texts


def guns_of(p, make=None):
    return sum(v[0] for k, v in p.seat["gear"].items() if make is None or k == make)


def test_guns_follow_the_real_world(db):
    us, jp, de = Player(db, "SAM", "OMAHA"), Player(db, "KEN", "OSAKA"), Player(db, "UWE", "NURNBERG")
    assert 80 < guns_of(us) < 130 and guns_of(jp) <= 4 and 8 < guns_of(de) < 30
    assert list(us.seat["gear"]) == [1] and list(de.seat["gear"]) == [3]
    t = {r["country"]: r["n"] for r in db.execute(
        "SELECT make country, sum((SELECT sum((v.value->>0)::int) FROM jsonb_each(gear) v)) n FROM place GROUP BY make").fetchall()}
    assert t[1] > sum(n or 0 for k, n in t.items() if k != 1)          # half the world's guns are American


def test_rounds_fit_only_their_own_make():
    w = World.__new__(World)
    assert w.gunners({"1": [50, 0], "3": [0, 5000]}, 60) == 0          # American rifles, European cartridges
    assert w.gunners({"1": [50, 1000], "3": [10, 200]}, 60) == 60
    g1 = {"1": [50, 1000]}
    assert w.gunners(g1, 30, fire=True) == 30 and g1 == {"1": [50, 400]}
    assert w.gunners(g1, 30) == 20                                     # and next time only twenty can shoot
    assert w.power(100, 0, 60) > 3 * w.power(100, 0, 0)


def test_guns_weigh_and_bread_gives_way(db):
    p = Player(db, "ABE", "OMAHA")
    n = guns_of(p)
    p.order(slip(p, ("HEAD", "WEST", 2), "RETURN", men=20, carts=5, cargo=9999, guns=20, rounds=5000))
    turn(db, p)
    b = db.execute("SELECT * FROM party WHERE owner=%s", (p.wid,)).fetchone()
    assert b["gear"]["1"][0] == 20 and b["gear"]["1"][1] == 5000
    assert b["food"] + 20 <= 5 * R.CART_LOAD - (5000 - 800) / R.ROUNDS_PER_RATION + 20 * R.BACK_MAX
    assert guns_of(p) == n - 20


def test_ships_are_rare_and_cross_oceans(db, monkeypatch):
    safe_roads(monkeypatch)
    assert db.execute("SELECT count(*) n FROM ship").fetchone()["n"] == R.SHIPS
    p = Player(db, "ROB", "NORFOLK")
    w = World(db)
    port = db.execute("SELECT id FROM place WHERE make=1 AND name='NORFOLK' OR name='ATLANTIC CITY' OR name='SAVANNAH' LIMIT 1").fetchone()
    far = db.execute("SELECT p.id FROM place p JOIN cell c USING (id) WHERE make=3 AND lat BETWEEN 36 AND 50 AND lon < -1 ORDER BY lon LIMIT 1").fetchone()["id"]
    assert w.paths.find(p.seat["id"], far, 0) is None
    p.order(slip(p, ("GO", far), "STORM", men=100, flags=W.F_BOAT))
    turn(db, p)
    assert not db.execute("SELECT 1 FROM party WHERE owner=%s", (p.wid,)).fetchone(), "a raft must not cross the Atlantic"
    # launch her from the nearest shore town and move the player there
    shore = next(r["id"] for r in db.execute("SELECT p.id FROM place p JOIN cell c USING (id) WHERE make=1 AND lon > -82 AND lat BETWEEN 30 AND 45 "
                 "AND owner IS NULL ORDER BY lon DESC").fetchall() if w.paths.find(r["id"], far, 2, r["id"]))
    db.execute("UPDATE place SET owner=NULL WHERE id=%s", (p.seat["id"],))
    db.execute("UPDATE place SET owner=%s, belief=id, pop=600, food=40000, scrap=900, arms=200, gear='{\"1\":[140,20000]}' WHERE id=%s", (p.wid, shore))
    db.execute("UPDATE warlord SET seat=%s WHERE id=%s", (shore, p.wid))
    db.execute("UPDATE ship SET cell=%s, crew=NULL WHERE id=1", (shore,))
    World(db).know(p.wid, "", [dict(kind=W.OWN, cell=shore, day=75, name="PORT", a=600, b=0)])
    turn(db, p)
    assert p.seat["ships"] == 1
    p.order(slip(p, ("GO", far), "STORM", men=140, arms=140, carts=60, cargo=1000, guns=140, rounds=20000, flags=W.F_SHIP | W.F_LEAD))
    for _ in range(120):
        turn(db, p)
        if p.seat["h"] and p.seat["id"] == far:
            break
    print("\n".join(p.texts[-6:]))
    assert p.seat["id"] == far, "the yanks took the mainland"
    assert p.seat["gear"][1][1] < 20000 and db.execute("SELECT cell FROM ship WHERE id=1").fetchone()["cell"] != shore


def test_the_warlord_moves_and_the_mail_follows(db, monkeypatch):
    safe_roads(monkeypatch)
    monkeypatch.setattr(R, "FORAGE", [1] * 12)
    p = Player(db, "IDA", "PRAGUE")
    old = p.seat["id"]
    near = sorted((m for m in p.marks.values() if m["kind"] == W.FREE), key=lambda m: g.days(m["cell"], old))
    new, third = near[0], near[1]
    for t in (new, third):
        db.execute("UPDATE place SET owner=%s, last_word=75, belief=%s, food=9000 WHERE id=%s", (p.wid, old, t["cell"]))
        World(db).know(p.wid, "", [dict(kind=W.OWN, cell=t["cell"], day=75, name=t["name"], a=1, b=0)])
    # someone is out when he leaves, and will come home to an empty chair
    p.order(slip(p, ("HEAD", "SOUTH", 4), "RETURN"), slip(p, ("GO", new["cell"]), men=20, carts=5, cargo=200, flags=W.F_LEAD))
    turn(db, p)
    assert p.seat["h"] == 0 and p.seat["pop"] == 20                       # on the road
    for _ in range(12):
        turn(db, p)
    assert p.seat["id"] == new["cell"]
    belief = lambda c: db.execute("SELECT belief FROM place WHERE id=%s", (c,)).fetchone()["belief"]
    assert belief(old) == new["cell"] and belief(third["cell"]) == old    # the third town has not heard
    turn(db, p, days=25)
    assert any("4 days south" in t for t in p.texts), p.texts             # sent on from the old seat
    World(db).send_news(p.wid, third["cell"], "STALE NEWS")
    turn(db, p, days=20)
    assert any("STALE NEWS" in t for t in p.texts)
    db.execute("UPDATE place SET last_word=130 WHERE id=%s", (third["cell"],))
    p.order(dict(op=W.SPREAD))
    turn(db, p, days=20)
    print("\n".join(p.texts))
    assert belief(third["cell"]) == new["cell"]


def test_he_can_command_from_the_road_and_die_there(db, monkeypatch):
    safe_roads(monkeypatch)
    monkeypatch.setattr(R, "FORAGE", [1] * 12)
    p = Player(db, "LIL", "PRAGUE")
    p.order(slip(p, ("HEAD", "EAST", 20), "RETURN", men=10, flags=W.F_LEAD))
    turn(db, p, days=3)
    num = db.execute("SELECT num FROM party WHERE owner=%s", (p.wid,)).fetchone()["num"]
    p.order(dict(op=W.RECALL, num=num, steps=[(R.HEAD, 5, 2), (R.WAIT, 0, 30)]))
    turn(db, p, days=3)
    assert any("2 days south" in t for t in p.texts)                      # he hears it at once: he is there
    p.order(slip(p, ("HEAD", "EAST", 2)))
    turn(db, p)
    assert any("Only a town" in t for t in p.texts)
    monkeypatch.setattr(R, "FORAGE", [0] * 12)
    db.execute("UPDATE party SET food=0 WHERE owner=%s", (p.wid,))
    turn(db, p, days=30)
    assert any("You died on the road" in t for t in p.texts)
    assert not db.execute("SELECT alive FROM warlord WHERE id=%s", (p.wid,)).fetchone()["alive"]


def two_neighbours(db, monkeypatch):
    safe_roads(monkeypatch)
    monkeypatch.setattr(R, "FORAGE", [1] * 12)
    a, b = Player(db, "ANN", "PRAGUE"), Player(db, "BOB", "PRAGUE")
    for p in (a, b):
        db.execute("UPDATE place SET scrap=600, food=60000, pop=900 WHERE id=%s", (p.seat["id"],))
        p.gear = lambda p=p: db.execute("SELECT gear FROM place WHERE id=%s", (p.seat["id"],)).fetchone()["gear"].get("3", [0, 0])
    db.execute("""UPDATE place SET gear='{"3":[50,20000]}' WHERE id=%s""", (a.seat["id"],))
    db.execute("""UPDATE place SET gear='{"3":[50,0]}' WHERE id=%s""", (b.seat["id"],))
    return a, b


def test_letters_go_both_ways(db, monkeypatch):
    a, b = two_neighbours(db, monkeypatch)
    letter = "BROTHER, THE WINTER IS LONG AND YOUR WALLS ARE THIN. SEND ME WORD OF THE ROAD EAST, AND I WILL SEND YOU BREAD. " \
             "DO NOT TRUST THE MAN IN VIENNA. BURN THIS."
    assert len(letter) <= R.LETTER
    a.order(slip(a, ("GO", b.seat["id"]), "TALK", "RETURN", text=letter, cargo=6))
    for _ in range(60):
        turn(db, a, b)
    got = [t for t in b.texts if "A letter from ANN" in t]
    assert got and letter in got[0] and any("took your letter in" in t for t in a.texts)
    h = next(m["h"] for m in b.marks.values() if m.get("cell") == a.seat["id"])        # he can write back: he was told the road
    b.order(dict(op=W.SEND, origin=b.seat["h"], men=1, cargo=6, steps=[(R.GO, h, 0), (R.TALK, 0, 0)], text="NO."))
    turn(db, a, b, days=60)
    assert any('A letter from BOB' in t and '"NO."' in t for t in a.texts), b.texts


def offer(p, target, give, want, every=0, **kw):
    o = slip(p, ("GO", target), "RETURN", **kw)
    o["steps"][1:1] = [(R.OFFER, W.pack_good(*give[:2], every), give[2]), (R.FOR, W.pack_good(*want[:2]), want[2])]
    return o


def test_a_trade_route(db, monkeypatch):
    a, b = two_neighbours(db, monkeypatch)
    a.order(offer(a, b.seat["id"], (R.ROUNDS, 3, 1000), (R.FOOD, 0, 300), every=30, cargo=6))
    turn(db, a, b, days=40)
    said = next(t for t in b.texts if "offers a bargain" in t)
    assert "You give 300 rations for 1000 European rounds, every 30 days" in said
    assert a.gear()[1] == 20000                                            # nothing moves until he agrees
    b.order(dict(op=W.DEAL, id=99, what=W.ACCEPT), dict(op=W.DEAL, id=int(re.search(r"ACCEPT (\d+)", said)[1]), what=W.ACCEPT, flags=4 << W.PACK_SHIFT))
    turn(db, a, b, days=130)
    print("\n".join(t for p in (a, b) for t in p.texts if "argain" in t))
    trips = sum("a caravan brought 1000 European rounds" in t for t in b.texts)
    assert trips >= 2 and b.gear()[1] == 1000 * trips
    assert sum("are bringing 300 rations" in t for t in a.texts) >= 2
    assert any("no bargain 99" in t for t in b.texts)
    b.order(dict(op=W.DEAL, id=1, what=W.END))
    turn(db, a, b, days=80)
    assert any("would not trade with us" in t for t in a.texts), a.texts[-5:]
    n = b.gear()[1]
    turn(db, a, b, days=40)
    assert b.gear()[1] == n


def test_robbers_take_the_caravan(db, monkeypatch):
    a, b = two_neighbours(db, monkeypatch)
    a.order(offer(a, b.seat["id"], (R.GUNS, 3, 20), (R.FOOD, 0, 200), cargo=6))
    turn(db, a, b, days=40)
    b.order(dict(op=W.DEAL, id=int(re.search(r"ACCEPT (\d+)", " ".join(b.texts))[1]), what=W.ACCEPT))
    for _ in range(60):
        turn(db, a, b)
        c = db.execute("SELECT * FROM party WHERE route IS NOT NULL").fetchone()
        if c:
            break
    assert a.gear()[0] == 30
    w = World(db)
    w.moving = True
    thief = w.launch(b.wid, "band", c["path"][-1], a.seat["id"], men=80, arms=80, food=900.0, plan=[[R.HOLD, 0, 9]], belief=b.seat["id"])
    thief["cell"], thief["leg"] = c["cell"], "hold"
    w.save(thief)
    for _ in range(20):
        if w.meet(w.party(c["id"])):
            break
    assert w.guns(w.party(thief["id"])["gear"]) == 20                      # the thief has the guns
    turn(db, a, b, days=60)
    assert any("has not come back" in t for t in a.texts)                  # and all ANN knows is that nobody returned


def test_a_hostile_year(db):
    """Many warlords, random orders of every kind, a year of it. Nothing may
    break, go negative, or leak a satchel that will not decode."""
    rng = random.Random(9)
    ps = [Player(db, f"W{i}", rng.choice(["CAIRO", "LYON", "OSAKA", "PRAGUE", None])) for i in range(12)]
    for day in range(int(os.environ.get("LOGISTICA_TEST_DAYS", 360))):
        for p in ps:
            if rng.random() < .15 and db.execute("SELECT alive FROM warlord WHERE id=%s", (p.wid,)).fetchone()["alive"]:
                cells = [m["h"] for m in p.marks.values()] + [rng.randrange(60)]
                own = [m["h"] for m in p.marks.values() if m["kind"] == W.OWN and not m["num"]] or [p.seat["h"]]
                nums = [m["num"] for m in p.marks.values() if m["num"]] or [7]
                f, s = rng.randint(4, 9), rng.randint(0, 1)
                plan = [(rng.choice([1, 2]), 0, 0)] + [(rng.randint(1, 13), 0, 0) for _ in range(rng.randrange(6))]
                plan = [(v, rng.choice(cells) if v == R.GO else rng.randint(1, 8), rng.choice([0, 1, 5, 12, 65535]))
                        for v, _, _ in plan]
                os_ = [dict(op=W.SEND, flags=rng.choice([0, 0, 1, 2, 4, 8, 16, 24, 31, 100, 255]), guns=rng.choice([0, 0, 5, 300]), rounds=rng.choice([0, 200, 9000]),
                            make=rng.choice([0, 0, 3]), origin=rng.choice(own), men=rng.choice([1, 1, 5, 50, 900]),
                            arms=rng.choice([0, 40]), carts=rng.choice([0, 5]), cargo=rng.choice([0, 200, 65535]),
                            text="HELLO THERE"[:rng.randrange(12)], steps=plan),
                       dict(op=W.WORK, origin=rng.choice(own), work=[f, s, 10 - f - s, 0]),
                       dict(op=W.SPREAD), dict(op=W.DEAL, id=rng.randint(1, 30), what=rng.choice([1, 1, 2])),
                       offer(p, rng.choice([q.seat["id"] for q in ps if q is not p and q.seat["id"]] or [p.seat["id"]]),
                             (R.FOOD, 0, 50), (R.ROUNDS, 3, 60), rng.choice([0, 20]), men=2, cargo=16) if p.seat["h"] else dict(op=W.SPREAD),
                       dict(op=W.RECALL, num=rng.choice(nums), steps=plan),
                       dict(op=W.AMBITION, kind=rng.randrange(6), n=rng.randrange(2000), name=rng.choice(["LONDON", "VIENNA", "NARNIA", ""]))]
                p.order(*rng.sample(os_, 3))
        turn(db, *ps)
        assert not db.execute("SELECT 1 FROM warlord w LEFT JOIN party p ON p.id=w.party WHERE alive AND w.party IS NOT NULL AND p.id IS NULL").fetchone()
        bad = "(value->>0)::int < 0 OR (value->>1)::int < 0"
        assert not db.execute(f"SELECT 1 FROM place, jsonb_each(gear) WHERE {bad} UNION ALL SELECT 1 FROM party, jsonb_each(gear) WHERE {bad}").fetchone()
    r = db.execute("SELECT count(*) FILTER (WHERE kind='camp') camps, count(*) FILTER (WHERE owner IS NOT NULL) owned FROM place").fetchone()
    print(r, sum(len(p.texts) for p in ps), "reports")
    print("\n".join(rng.sample([t for p in ps for t in p.texts], 40)))


def on_disk(w, data):
    text = disks.from_petscii(d64.D64(data).read("INBOX"))
    return [W.unpack_report(cipher.unseal(bytes(w["key"]), e)) for e in cipher.dearmour(text)]


def test_players_and_their_disks(db, tmp_path):
    from logistica import players
    w = players.add(db, "Nell", None, "PRAGUE")                 # no email: nothing is posted
    assert not db.execute("SELECT 1 FROM outbox").fetchone()
    with pytest.raises(players.No):
        players.add(db, "OTTO", "not an address")
    o = players.add(db, "OTTO", "otto@example.org")
    with pytest.raises(players.No):
        players.add(db, "OTTO TWO", "OTTO@example.org")
    first = d64.D64(disks.make(db, w, *disks.due(db, w)))
    assert first.read("LOGISTICA") and first.read("CODEBOOK").decode().strip() == players.codebook(w)
    game = World(db)
    for _ in range(3):
        game.turn()
        for x in (w, o):
            mail.send_satchels(db, game, game.warlord(x["id"]))
        assert players.write_turn(db, tmp_path, game.day) == 2
    f = tmp_path / f"turn-{game.day:05d}" / "report-nell.d64"
    assert list(d64.D64(f.read_bytes()).files()) == ["INBOX"]   # only the first disk carries the game
    assert [r["serial"] for r in on_disk(w, f.read_bytes())] == [2, 3, 4]        # no orders yet: he may have missed some
    with pytest.raises(cipher.Garbled):
        on_disk(o, f.read_bytes())                              # nobody else can open it
    ids = {d64.D64(p.read_bytes()).sec(18, 0)[0xA2:0xA4].tobytes() for p in tmp_path.glob("*/*.d64")}
    assert len(ids) == 6                                        # or a 1541 would not notice the swap
    new = players.rekey(db, players.get(db, str(w["id"])))
    assert new["key"] != w["key"] and new["key"][:2] == w["key"][:2]
    again = disks.make(db, new, *players.disk(db, new, True))
    assert len(on_disk(new, again)) == 4 and d64.D64(again).read("LOGISTICA")    # a new start, sealed with the new book
    with pytest.raises(cipher.Garbled):
        on_disk(w, again)
    players.remove(db, new)
    assert not players.get(db, str(w["id"]))["alive"]
    assert not db.execute("SELECT 1 FROM place WHERE owner=%s", (w["id"],)).fetchone()


def test_petscii():
    code = cipher.armour(cipher.seal(bytes(16), 1, 5, bytes(range(60))))
    disk = disks.to_petscii(code)
    assert set(disk) <= {13, *range(0x20, 0x5B)} and cipher.dearmour(disks.from_petscii(disk)) == cipher.dearmour(code)
    shifted = bytes(c + 0x80 if 0x41 <= c <= 0x5A else 0xA0 if c == 32 else c for c in disk)      # saved in the other case
    for other in (shifted, code.lower().encode(), code.replace("\n", "\r\n").encode()):
        assert cipher.dearmour(disks.from_petscii(other)) == cipher.dearmour(code)


def test_crooked_disks_do_no_harm(db):
    p = Player(db, "VIC")
    env = cipher.seal(p.key, cipher.ORDERS, p.wid, W.pack_orders(1, [dict(op=W.WORK, origin=p.seat["h"], work=[7, 1, 1, 1])]))
    good, rng = order_disk(env), random.Random(4)
    assert "no OUTBOX" in p.mail("", bytes(d64.D64(name="EMPTY").d))
    assert "refused" in p.mail("", b"not a disk at all")
    loop = bytearray(good); at = sum(d64.SPT[:17]) * 256 + 256; loop[at:at + 2] = bytes([18, 1]); loop[at + 34:at + 64] = bytes(30)
    p.mail("", bytes(loop))                                     # a directory that chases its own tail
    for _ in range(150):
        bad = bytearray(good)
        for _ in range(rng.choice([1, 20, 2000])):
            bad[rng.randrange(sum(d64.SPT[:17]) * 256, sum(d64.SPT[:18]) * 256) if rng.random() < .7 else rng.randrange(len(bad))] = rng.randrange(256)
        p.mail("", bytes(bad))
    assert db.execute("SELECT count(*) n FROM orders WHERE warlord=%s", (p.wid,)).fetchone()["n"] == 1
    assert "already had it" in p.mail("", good)
    assert db.execute("SELECT 1 FROM outbox WHERE to_addr=%s AND body LIKE '%%already reached us%%'", (p.addr,)).fetchone()


def test_a_turn_by_hand(db, tmp_path, monkeypatch):
    from logistica import manual, players
    safe_roads(monkeypatch)
    ann, bob, cy = (players.add(db, n, None, "PRAGUE") for n in ("Ann Lee", "BOB", "CY"))
    assert manual.write_reports(db, tmp_path) == 3
    assert d64.D64((tmp_path / "report-ann-lee.d64").read_bytes()).read("LOGISTICA")
    disk = lambda w, seq, *o: order_disk(cipher.seal(bytes(w["key"]), cipher.ORDERS, w["id"], W.pack_orders(seq, o)))
    work = dict(op=W.WORK, origin=1, work=[6, 1, 1, 2])
    (tmp_path / "Order-BOB.D64").write_bytes(disk(bob, 1, work))
    (tmp_path / "order-ann-lee.d64").write_bytes(disk(ann, 1, work) + bytes(683))       # with error bytes
    (tmp_path / "order-cy.d64").write_bytes(bytes(disks.SIZES[0]))
    good, bad = manual.check(db, tmp_path)
    assert {w["name"] for _, w, *_ in good} == {"ANN LEE", "BOB"} and [p.name for p, _ in bad] == ["order-cy.d64"]
    day = World(db).day
    now, read = manual.run(db, tmp_path)
    assert now == day + 1 and not db.execute("SELECT 1 FROM outbox").fetchone()         # nothing is mailed
    done = tmp_path / "done" / f"turn-{now:05d}"
    assert manual.write_reports(db, tmp_path, done, read) == 3
    assert (done / "Order-BOB.D64").exists() and not (tmp_path / "Order-BOB.D64").exists() and (done / "report-cy.d64").exists()
    assert on_disk(bob, (tmp_path / "report-bob.d64").read_bytes())[-1]["seat"]["work"] == [6, 1, 1, 2]
    (tmp_path / "order-bob.d64").write_bytes(disk(bob, 1, work))                        # he forgot to seal new ones
    assert manual.check(db, tmp_path)[0][0][3] is None
    manual.run(db, tmp_path)
    assert db.execute("SELECT count(*) n FROM orders WHERE warlord=%s", (bob["id"],)).fetchone()["n"] == 1


@pytest.mark.parametrize("town", ["PRAGUE", ""])
def test_playtesters_start_together(db, town):
    db.execute("INSERT INTO meta VALUES ('playtest', %s)", (town,))
    ps = [Player(db, f"T{i}", "OSAKA" if i else None) for i in range(10)]
    seats = [p.seat["id"] for p in ps]
    gaps = [min(g.days(a, b) for b in seats if b != a) for a in seats]
    print([World(db).name(s) for s in seats], [round(x, 1) for x in gaps], round(max(g.days(a, b) for a in seats for b in seats), 1))
    assert len(set(seats)) == 10 and all(2.99 <= x <= 6 for x in gaps)
    w = World(db)
    assert all(w.paths.mass[s] == w.paths.mass[seats[0]] for s in seats)
    print(ps[1].texts[0])
    for i, p in enumerate(ps[1:], 1):
        near = min(seats[:i], key=lambda s: g.days(s, p.seat["id"]))
        assert f"raised a banner at {w.name(near)}" in p.texts[0]
        assert any(m["cell"] == near for m in p.marks.values())     # so he can send someone today
    a, b = ps[1], min((q for q in ps if q is not ps[1]), key=lambda q: g.days(q.seat["id"], ps[1].seat["id"]))
    db.execute("DELETE FROM meta WHERE k='playtest'")
    assert min(g.days(Player(db, "LATE").seat["id"], s) for s in seats) >= 12
