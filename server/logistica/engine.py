# Copyright (C) 2026 phaedra042
# SPDX-License-Identifier: GPL-3.0-or-later
"""The world moves one day at a time, and nobody knows anything until
somebody walks home and says so."""
import json
import math
import random
import re
import secrets
from . import cipher, grid as g, rules as R, wire as W
from .db import HERE, seed_guns
from .path import Paths

ECONOMY = (HERE / "economy.sql").read_text()
_paths = {}


def number(n, word):
    n = int(n)
    return f"{n} {word if n != 1 else word.rstrip('s')}"


class World:
    def __init__(self, db):
        self.db = db
        self.day = int(self.meta("day"))
        self.seed = int(self.meta("seed"))
        if self.seed not in _paths:
            import numpy as np
            t = np.zeros(g.NCELLS, np.uint8)
            m = np.zeros(g.NCELLS, np.int32)
            rows = self.q("SELECT id, terrain, landmass FROM cell")
            ids = [r["id"] for r in rows]
            t[ids] = [r["terrain"] for r in rows]
            m[ids] = [r["landmass"] for r in rows]
            _paths[self.seed] = Paths(t, m)
        self.paths = _paths[self.seed]
        self.rng = random.Random(f"{self.seed}/{self.day}")
        self.moving = False                     # has the day's walking begun?
        self.pending_marks = []                 # what a steward's answer adds to the map

    # -- small tools -------------------------------------------------------
    def q(self, sql, *a):
        return self.db.execute(sql, a).fetchall()

    def one(self, sql, *a):
        return self.db.execute(sql, a).fetchone()

    def x(self, sql, *a):
        self.db.execute(sql, a)

    def meta(self, k):
        return self.one("SELECT v FROM meta WHERE k=%s", k)["v"]

    def place(self, cell):
        return self.one("SELECT * FROM place WHERE id=%s", cell)

    def warlord(self, wid):
        return self.one("SELECT * FROM warlord WHERE id=%s", wid)

    def name(self, cell):
        """For the umpire's chronicle only."""
        p = self.one("SELECT name FROM place WHERE id=%s", cell)
        return p["name"] if p else f"map {g.ref(cell)}"

    def way(self, a, b):
        """How b lies from a, in words: '3 marches north-east'."""
        n = max(1, round(g.days(a, b)))
        return f"{n} march{'es' if n > 1 else ''} {g.COMPASS[g.bearing(a, b)].lower()}"

    def where(self, cell, wid):
        """Name a spot the only way this warlord could follow."""
        ks = self.q("SELECT cell, name FROM known WHERE warlord=%s AND (seen OR cell=%s)", wid, cell)
        here = self.place(cell)
        if here:
            return here["name"]
        k = min(ks, key=lambda r: g.days(r["cell"], cell), default=None)
        if not k:
            return "a place with no name"
        return k["name"] if k["cell"] == cell else f"{self.way(k['cell'], cell)} of {k['name']}"

    def terrain(self, cell):
        return self.paths.t[cell]

    def log(self, text, wid=None):
        self.x("INSERT INTO chronicle (day, warlord, text) VALUES (%s,%s,%s)", self.day, wid, text)

    # -- knowledge ---------------------------------------------------------
    def know(self, wid, text, marks=(), carrier=None, at=None):
        """Write a report: in somebody's satchel, lying in a town waiting for the
        warlord, or, with neither, in his hands now."""
        text = re.sub(r"\bnear (\d+ march)", r"\1", " ".join(text.split()), flags=re.I)
        now = not carrier and at is None
        self.x("INSERT INTO report (warlord, seen, carrier, at, text, marks, delivered) VALUES (%s,%s,%s,%s,%s,%s,%s)",
               wid, self.day, carrier, at, text, json.dumps(list(marks)), self.day if now else None)
        if now:
            self.learn(wid, marks)

    def read_mail(self, wid, where, value):
        """The warlord opens a satchel (where='carrier') or a pile of letters (where='at')."""
        for r in self.q(f"UPDATE report SET delivered=%s, carrier=NULL, at=NULL WHERE warlord=%s AND {where}=%s "
                        "AND delivered IS NULL RETURNING marks", self.day, wid, value):
            self.learn(wid, r["marks"])

    def collect(self, wid, cell, pid):
        """Someone is leaving for wherever he is: take what has been waiting."""
        self.x("UPDATE report SET carrier=%s, at=NULL WHERE warlord=%s AND at=%s AND delivered IS NULL", pid, wid, cell)

    def learn(self, wid, marks):
        """News has arrived: give every new place a number of the warlord's own."""
        for m in marks:
            if m["kind"] in (W.OWN, W.FREE, W.RIVAL, W.DEPOT, W.RUIN):
                seen = m["kind"] in (W.OWN, W.DEPOT, W.RUIN) or m["a"] > 0 or bool(m.get("road"))
                self.x("INSERT INTO known SELECT %s, coalesce(max(h),0)+1, %s, %s, %s, %s FROM known WHERE warlord=%s "
                       "ON CONFLICT (warlord, cell) DO UPDATE SET name=excluded.name, seen=known.seen OR excluded.seen, "
                       "ours=known.ours OR excluded.ours", wid, m["cell"], m["name"], seen, m["kind"] == W.OWN, wid)

    def cell_of(self, wid, h):
        k = self.one("SELECT * FROM known WHERE warlord=%s AND h=%s", wid, h)
        return k and k["cell"]

    def mark_place(self, p, wid):
        m = dict(cell=p["id"], day=self.day, a=round(p["pop"]), name=p["name"])
        if p["owner"] == wid:
            m.update(kind=W.OWN, b=round(p["food"] / 10))
        elif p["owner"]:
            m.update(kind=W.RIVAL, b=p["owner"])
        else:
            m.update(kind=W.FREE, b=self.defenders(p))
        return m

    def glimpse(self, p, wid):
        """What can be told of a town from the hills around it."""
        m = self.mark_place(p, wid)
        return dict(m, a=int(round(m["a"], -1)) or 10, b=m["b"] if m["kind"] == W.RIVAL else 0)

    # -- old world iron ----------------------------------------------------
    @staticmethod
    def guns(gear):
        return sum(v[0] for v in gear.values())

    @staticmethod
    def pool(a, b):
        """Put gear b in with gear a. Makes never mix."""
        for k, (n, m) in b.items():
            v = a.setdefault(k, [0, 0])
            v[0] += int(n)
            v[1] += int(m)
        for k in [k for k, v in a.items() if v == [0, 0]]:
            del a[k]
        return a

    @staticmethod
    def gunners(gear, men, fire=False):
        """How many can fight with a loaded gun of the right make. fire: and do."""
        n = 0
        for k, v in sorted(gear.items(), key=lambda t: -min(t[1][0], t[1][1])):
            use = min(int(men) - n, v[0], v[1] // R.ROUNDS_A_FIGHT)
            if use > 0:
                n += use
                if fire:
                    v[1] -= use * R.ROUNDS_A_FIGHT
        return n

    @staticmethod
    def weight(gear, men):
        """What the ironmongery weighs, in rations."""
        guns, rounds = sum(v[0] for v in gear.values()), sum(v[1] for v in gear.values())
        return max(0, guns - men) * R.GUN_WEIGHT + max(0, rounds - R.POUCH * min(guns, men)) / R.ROUNDS_PER_RATION

    def load(self, p):
        """Everything on the carts that is not dinner."""
        g_ = p.get("goods")
        return self.weight(p.get("gear") or {}, max(1, p["men"])) + (g_["n"] * R.GOODS_WEIGHT[g_["kind"]] if g_ else 0)

    @staticmethod
    def list_guns(gear):
        return ", ".join(f"{v[0]} {R.MAKES[int(k)].capitalize()} guns with {v[1]} rounds" for k, v in sorted(gear.items()) if v != [0, 0])

    def lighten(self, p):
        """Leave behind the iron they can no longer carry."""
        room = p["men"] * R.BACK_LOAD + p["carts"] * R.CART_LOAD + (10 ** 6 if self.terrain(p["cell"]) == R.SEA else 0)
        for k in sorted(p["gear"], key=lambda k: p["gear"][k][0]):
            v = p["gear"][k]
            over = self.weight(p["gear"], p["men"]) - room
            if over > 0:
                v[1] -= min(v[1], math.ceil(over * R.ROUNDS_PER_RATION))
            over = self.weight(p["gear"], p["men"]) - room
            if over > 0:
                v[0] -= min(v[0], math.ceil(over / R.GUN_WEIGHT))
        self.pool(p["gear"], {})

    def ships_at(self, cell):
        return self.q("SELECT s.* FROM ship s LEFT JOIN party p ON p.id=s.crew AND p.ship=s.id WHERE s.cell=%s AND p.id IS NULL "
                      "ORDER BY s.id", cell)

    def way_to(self, p, target):
        """The road for this party, by whatever it has to cross water with."""
        if p["ship"]:
            return self.paths.find(p["cell"], target, 2, self.one("SELECT cell FROM ship WHERE id=%s", p["ship"])["cell"])
        return self.paths.find(p["cell"], target, 0) or (self.paths.find(p["cell"], target, 1) if p["boat"] else None)

    def leads(self, p):
        """Does the warlord himself ride with this party?"""
        return bool(p["owner"]) and self.warlord(p["owner"])["party"] == p["id"]

    def defenders(self, p):
        return p["guard"] + int(p["pop"] * .2)

    def describe(self, p, wid):
        need = max(1, p["pop"] + p["guard"])
        if p["owner"] == wid:
            t = (f"{p['name']} holds. {number(p['pop'], 'souls')}, {number(p['food'], 'rations')} "
                 f"({int(p['food'] / need)} days), {int(p['scrap'])} scrap, {int(p['arms'])} arms, "
                 f"{p['horses']} horses, {p['guard']} guards, walls {p['walls']}.")
            if p["gear"]:
                t += f" {self.list_guns(p['gear'])}."
            for sh in self.ships_at(p["id"]):
                t += f" The {sh['name']} lies in the harbour, and she floats."
            return t + (f" They have been hungry {number(p['hungry'], 'days')}." if p["hungry"] else "")
        d = p["food"] / need
        larder = "starving" if d < 5 else "hungry" if d < 20 else "fed" if d < 60 else "fat"
        who = "answers to no one"
        if p["owner"]:
            who = f"answers to {self.warlord(p['owner'])['name']}"
        about = lambda n: int(round(n, -1)) or 10
        share = self.guns(p["gear"]) / max(1, self.defenders(p))
        iron = "Everyone has a gun." if share > .9 else "Half of them have guns." if share > .4 else \
            "A few guns." if share > .05 else "No guns to speak of."
        iron += "".join(f" A ship lies here, the {sh['name']}, and she floats." for sh in self.ships_at(p["id"]))
        return (f"{p['name']} {who}. About {about(p['pop'])} souls, {larder}. "
                f"{about(self.defenders(p))} could fight. Walls {p['walls']}, {p['horses']} horses. {iron}")

    # -- the road ----------------------------------------------------------
    def speed(self, p):
        """Tenths of a march a day. Food rides on carts first and backs after."""
        base = R.SPEED_CART if p["carts"] else R.SPEED_HORSE if p["mounted"] else R.SPEED_FOOT
        men = max(1, p["men"])
        cart = max(0, p["carts"] * R.CART_LOAD - self.load(p))
        extra = (p["food"] - cart) / men - (R.HORSE_FREE if p["mounted"] else R.BACK_LOAD)
        return base * (1 - R.BACK_DRAG * min(max(0, extra), R.BACK_MAX - R.BACK_LOAD))

    def capacity(self, p):
        """Rations they can carry on top of their guns and cartridges."""
        cap = p["men"] * p["pack"] + p["carts"] * R.CART_LOAD - self.load(p)
        if self.terrain(p["cell"]) == R.SEA:
            cap = max(cap, 0) + p["men"] * (R.SHIP_LOAD if p["ship"] else R.RAFT_LOAD)
        return max(0, cap)

    def estimate(self, path, speed, days_food, boat=0):
        """An honest clerk's guess at days one way: food carried, then foraging."""
        t = self.paths.cost(path, boat) / speed
        return math.ceil(t + max(0, t - days_food) * .9)

    def free_num(self, wid):
        used = {r["num"] for r in self.q("SELECT num FROM party WHERE owner=%s UNION "
                                         "SELECT num FROM expected WHERE warlord=%s", wid, wid)}
        last = self.one("SELECT max(id) m FROM party")["m"] or 0
        for i in range(255):
            n = (last + i) % 255 + 1
            if n not in used:
                return n
        return 0

    def launch(self, wid, kind, origin, target, via=None, boat=0, path=None, **kw):
        path = path or self.paths.find(origin, target, boat)
        if not path:
            return None
        p = dict(owner=wid, num=self.free_num(wid) if wid else 0, kind=kind, plan=[], pc=0, men=1, arms=0,
                 carts=0, food=0.0, scrap=0.0, mounted=False, target_party=None, orders=None, letter=None,
                 pack=R.BACK_LOAD, gear={}, ship=None, belief=None, hops=0, route=None, goods=None,
                 halted=None, leg="out", until_day=0, due=None)
        p.update(kw)
        p.update(boat=boat, origin=origin, cell=origin, target=target, path=path, sent=self.day)
        p["leg_from"] = self.day - (not self.moving)            # sent at dawn, they walk today
        if p["due"] is None:
            one = self.estimate(path, self.speed(p), p["food"] / max(1, p["men"]), boat)
            p["due"] = self.day + (one if p["leg"] == "back" else 2 * one)
        plan, gear = p["plan"], p["gear"]
        p["plan"], p["gear"] = json.dumps(plan), json.dumps(gear)
        if p["orders"] is not None:
            p["orders"] = json.dumps(p["orders"])
        goods = p["goods"]
        p["goods"] = json.dumps(goods) if goods else None
        cols = list(p)
        p["id"] = self.one(f"INSERT INTO party ({','.join(cols)}) VALUES ({','.join(['%s'] * len(cols))}) "
                           "RETURNING id", *p.values())["id"]
        p.update(step=0, progress=0.0, hunger=0, plan=plan, gear=gear, goods=goods)
        return p

    def courier(self, wid, origin, target, rider=False, pack=R.BACK_LOAD, **kw):
        """One man, two days' food unless told otherwise, off the books of the place that sends him."""
        pl = self.place(origin)
        if pl["pop"] < 2:
            return None
        kw.setdefault("belief", pl["belief"] or self.warlord(wid)["seat"])
        mounted = bool(rider and pl["horses"] > 0)
        food = min(pack, pl["food"])
        kw["pack"] = pack
        p = self.launch(wid, "courier", origin, target, mounted=mounted, food=food, **kw) or \
            self.launch(wid, "courier", origin, target, boat=1, mounted=mounted, food=food, **kw)
        if p:
            self.x("UPDATE place SET pop=pop-1, food=food-%s, horses=horses-%s WHERE id=%s",
                   food, int(mounted), origin)
        return p

    def runner(self, b, target, pack=R.BACK_LOAD, **kw):
        """The same, but he leaves from a band in the field."""
        if b["men"] < 2:
            return None
        food = min(pack, b["food"])
        kw = dict(dict(belief=b["belief"], pack=pack), **kw)
        c = self.launch(b["owner"], "courier", b["cell"], target, food=food, **kw) or \
            self.launch(b["owner"], "courier", b["cell"], target, food=food, boat=1, **kw)
        if c:
            b["men"] -= 1
            b["food"] -= food
        return c

    def send_news(self, wid, origin, text, marks=()):
        """A steward writes to the warlord. A man must carry it, to where the
        steward thinks he is. If that is here, or nobody can go, it waits."""
        w, pl = self.warlord(wid), self.place(origin)
        if not w["alive"]:
            return
        if origin == w["seat"] and not w["party"]:
            return self.know(wid, text, marks)
        to = (pl["belief"] if pl["owner"] == wid else None) or w["seat"]
        c = self.courier(wid, origin, to, leg="back", belief=to) if to != origin else None
        if c:
            self.collect(wid, origin, c["id"])
            return self.know(wid, text, marks, c["id"])
        if pl["owner"] == wid:
            self.know(wid, text, marks, at=origin)

    def save(self, p):
        self.x("UPDATE party SET men=%s,arms=%s,carts=%s,food=%s,scrap=%s,mounted=%s,cell=%s,target=%s,path=%s,"
               "step=%s,progress=%s,leg=%s,hunger=%s,until_day=%s,plan=%s,pc=%s,leg_from=%s,boat=%s,ship=%s,gear=%s,belief=%s,hops=%s,due=%s,halted=%s,goods=%s,orders=%s WHERE id=%s",
               p["men"], p["arms"], p["carts"], p["food"], p["scrap"], p["mounted"], p["cell"], p["target"],
               p["path"], p["step"], p["progress"], p["leg"], p["hunger"], p["until_day"],
               json.dumps(p["plan"]), p["pc"], p["leg_from"], p["boat"], p["ship"], json.dumps(p["gear"]),
               p["belief"], p["hops"], p["due"], p["halted"], json.dumps(p["goods"]) if p["goods"] else None,
               json.dumps(p["orders"]) if isinstance(p["orders"], (list, dict)) else p["orders"], p["id"])

    def gone(self, p, why=""):
        """They will not be coming back, and nobody is told."""
        if why:
            self.log(f"{p['kind']} {p['num']} at {self.name(p['cell'])}: {why}", p["owner"])
        self.x("DELETE FROM report WHERE carrier=%s", p["id"])
        self.x("DELETE FROM party WHERE id=%s", p["id"])
        p["men"] = 0
        if self.leads(p):
            self.finish(p["owner"], f"Day {self.day}. You died on the road, {self.where(p['cell'], p['owner'])}. "
                                    f"Nobody will know for weeks.")

    def finish(self, wid, text, marks=()):
        """The end of a warlord."""
        w = self.warlord(wid)
        self.know(wid, f"{text} You ruled {self.day - w['joined']} days and your renown was {w['renown']}. "
                       f"Write JOIN to begin again.", marks)
        self.x("UPDATE warlord SET alive=false, party=NULL WHERE id=%s", wid)
        self.log(f"{w['name']} is finished", wid)
        self.x("DELETE FROM report WHERE warlord=%s AND delivered IS NULL", wid)
        self.x("DELETE FROM party WHERE owner=%s", wid)
        self.x("DELETE FROM depot WHERE owner=%s", wid)
        self.x("UPDATE route SET open=false, willing=false WHERE a=%s OR b=%s", wid, wid)

    def reroute(self, p, target, leg):
        path = self.way_to(p, target) or self.paths.find(p["cell"], target, 1)
        if not path:                                    # marooned: walk nowhere, live off the land
            path = [p["cell"]]
        p.update(path=path, step=0, progress=0.0, target=target, leg=leg, leg_from=self.day, halted=None)

    def nearest_own(self, wid, cell, but=None):
        ps = [r for r in self.q("SELECT id FROM place WHERE owner=%s", wid) if r["id"] != but]
        return min((r["id"] for r in ps), key=lambda c: g.days(c, cell), default=None)

    def go_home(self, p):
        """Bands go back where they came from. Messengers, and men alone, go to
        where they were told the warlord would be."""
        w = self.warlord(p["owner"])
        lead = w["party"] == p["id"]
        home = w["seat"] if lead else p["belief"] if p["kind"] == "courier" or p["men"] == 1 else p["origin"]
        for h in (home, p["belief"], w["seat"] if lead else None):
            o = h and self.place(h)
            if o and o["owner"] == p["owner"]:
                return self.reroute(p, h, "back")
        # nowhere he knows of is still ours: he will only find that out by going there
        self.reroute(p, self.nearest_own(p["owner"], p["cell"]) or p["cell"] if lead or p["cell"] == home else home or p["cell"], "back")

    def tell(self, p, text, marks=(), urgent=False):
        """Something for the warlord. If he is with them he sees it himself. If
        not it goes in the party's own satchel, to be read when they are home,
        unless it is urgent and a man can be spared."""
        wid = p["owner"]
        w = self.warlord(wid)
        if not w["alive"]:
            return
        if w["party"] == p["id"]:
            return self.know(wid, text, marks)
        if urgent and p["men"] > 1 and not (p["leg"] == "back" and p["target"] == p["belief"]):
            here = self.place(p["cell"])
            if here and here["owner"] == wid:
                return self.send_news(wid, p["cell"], text, marks)
            c = self.runner(p, p["belief"], leg="back")
            if c:
                return self.know(wid, text, marks, c["id"])
        self.know(wid, text, marks, p["id"])

    # -- a day on the road -------------------------------------------------
    @staticmethod
    def ahead(p, *verbs):
        """Is any of these still to be done on the slip?"""
        return p["leg"] != "back" and any(st[0] in verbs for st in (p["plan"] or [])[p["pc"]:])

    def resupply(self, p):
        """Fill the packs wherever a friend keeps a larder."""
        want = self.capacity(p) - p["food"] if p["kind"] != "raiders" else 0
        if self.ahead(p, R.DROP, R.TALK):
            want = min(want, p["men"])                          # do not strip a friend to fill the wagons
        if self.terrain(p["cell"]) != R.SEA and p["leg"] == "back":
            want = min(want, p["men"] * max(p["pack"], R.BACK_LOAD * 2) - p["food"])
        if want <= 0:
            return
        pl = self.place(p["cell"])
        if pl and pl["owner"] == p["owner"]:
            t = min(want, pl["food"])
            self.x("UPDATE place SET food=food-%s WHERE id=%s", t, pl["id"])
            p["food"] += t
            want -= t
        elif pl and p["men"] <= 2 and want >= 1 and self.rng.random() < .6:
            t = min(want, pl["food"], 2 * p["men"])             # strangers are fed, more often than not
            self.x("UPDATE place SET food=food-%s WHERE id=%s", t, pl["id"])
            p["food"] += t
            want -= t
        for d in self.q("SELECT * FROM depot WHERE cell=%s AND food>0", p["cell"]):
            if want > 0 and (d["owner"] == p["owner"] or self.rng.random() < .3):
                t = min(want, d["food"])
                self.x("UPDATE depot SET food=food-%s WHERE cell=%s AND owner=%s", t, d["cell"], d["owner"])
                p["food"] += t
                want -= t

    def travel(self, p):
        """One party, one day. May end in p['men'] == 0."""
        rng, here = self.rng, self.terrain(p["cell"])
        if p["men"] == 1 and rng.random() < R.HAZARD[here]:
            return self.gone(p, "never seen again")
        if here == R.GLASS and p["men"] > 1:
            sick = sum(rng.random() < .02 for _ in range(p["men"]))
            p["men"] -= sick
            if p["men"] <= 0:
                return self.gone(p, "died on the glass")
        self.resupply(p)
        points = 10 if here == R.SEA else self.speed(p)         # water carries carts, packs and horses alike
        self.lighten(p)
        if p["food"] >= p["men"]:
            p["food"] -= p["men"]
            p["hunger"] = 0
        else:
            found = min(R.FORAGE_CAP, sum(2 for _ in range(min(p["men"], 60)) if rng.random() < R.FORAGE[here]))
            if p["men"] > 60:
                found = min(R.FORAGE_CAP, p["men"] * 2 * R.FORAGE[here])
            p["food"] += found
            if p["food"] >= p["men"]:
                p["food"] -= p["men"]
                p["hunger"] = 0
                points = 0                                      # the day went on finding dinner
            else:
                short = 1 - p["food"] / p["men"]
                p["food"] = 0
                p["hunger"] += 1
                points /= 2
                if p["mounted"] and p["hunger"] >= 2:
                    p["mounted"], p["hunger"] = False, 0        # they ate the horses
                    p["food"] = 8.0 * p["men"]
                elif p["men"] == 1:
                    if p["hunger"] > 3:
                        return self.gone(p, "starved")
                else:
                    lost = sum(rng.random() < .05 * p["hunger"] * short for _ in range(p["men"]))
                    p["men"] -= lost
                    p["arms"] = min(p["arms"], p["men"])
                    p["carts"] = min(p["carts"], p["men"])
                    if p["men"] <= 0:
                        return self.gone(p, "starved to the last man")
        p["food"] = min(p["food"], self.capacity(p))
        if p["leg"] == "hold":
            return
        p["progress"] += points
        while p["step"] + 1 < len(p["path"]):
            nxt = p["path"][p["step"] + 1]
            boat = 2 if p["ship"] else 1
            c = self.paths.step_cost(p["cell"], nxt, boat)
            wet = self.terrain(nxt) == R.SEA
            port = None
            if wet and here != R.SEA:
                sh = p["ship"] and self.one("SELECT * FROM ship WHERE id=%s", p["ship"])
                if sh and (sh["cell"] != p["cell"] or sh["crew"] != p["id"]):
                    p["ship"], p["boat"], p["progress"] = None, 1, 0
                    self.tell(p, f"Day {self.day}. The {sh['name']} was gone when we came to the shore.")
                    return self.go_home(p) if p["leg"] == "out" else self.reroute(p, p["target"], "back")
                port = self.place(p["cell"])
                if not port or port["owner"] != p["owner"]:
                    port = None
                elif boat == 1:
                    c -= R.RAFT_BUILD                           # there are boats enough for a coasting trip at home
            if p["progress"] < c:
                break
            p["progress"] -= c
            if p["ship"] and (wet or here == R.SEA):            # she stays where they step ashore
                self.x("UPDATE ship SET cell=%s WHERE id=%s", nxt, p["ship"])
            if port:                                            # your own port stocks the hold
                t = min(p["men"] * (R.SHIP_LOAD if p["ship"] else R.RAFT_LOAD), port["food"])
                self.x("UPDATE place SET food=food-%s WHERE id=%s", t, port["id"])
                p["food"] += t
            p["cell"], here = nxt, self.terrain(nxt)
            p["step"] += 1
            p["food"] = min(p["food"], self.capacity(p))
            if p["kind"] != "raiders" and p["step"] + 1 < len(p["path"]):
                self.resupply(p)
            if self.meet(p):
                return
        heading = p["leg"] == "out" and p["kind"] == "band" and p["plan"][p["pc"]]
        if p["step"] + 1 >= len(p["path"]) or \
                heading and heading[0] == R.HEAD and self.day - p["leg_from"] >= max(1, heading[2]):
            self.arrive(p)

    def meet(self, p):
        """Strangers on the same day's walk. True if p is no more. Only raiders and
        bands sent to fight or to hold the road pick quarrels; the rest walk by."""
        def hostile(b):
            return b["kind"] == "raiders" or self.ahead(b, R.STORM, R.RAID, R.HOLD)
        for o in self.q("SELECT * FROM party WHERE cell=%s AND id<>%s AND owner IS DISTINCT FROM %s AND men>0",
                        p["cell"], p["id"], p["owner"]):
            if not (hostile(p) or hostile(o)) or self.rng.random() > .5:
                continue
            big, small = (p, o) if p["men"] >= o["men"] else (o, p)
            if hostile(big) and big["men"] >= 4 and small["men"] <= 2:
                if big["owner"]:
                    who = self.warlord(small["owner"])["name"] if small["owner"] else "nobody"
                    said = f' He carried a letter: "{small["letter"]}"' if small["letter"] else ""
                    if small["orders"]:
                        said = " His satchel was in code."
                    self.tell(big, f"Day {self.day}. Near {self.where(big['cell'], big['owner'])} we took a messenger "
                                                f"of {who}, heading {g.COMPASS[g.bearing(big['cell'], small['target'])].lower()}.{said}")
                    if big is not p:
                        self.save(big)
                self.gone(small, "taken on the road")
                if small is p:
                    return True
            elif big["men"] >= 4 and small["men"] >= 4 and "band" in (big["kind"], small["kind"]):
                a, b = self.strength(big), self.strength(small)
                r = a * self.rng.uniform(.8, 1.25) / (b * self.rng.uniform(.8, 1.25))
                win, lose = (big, small) if r > 1 else (small, big)
                r = max(r, 1 / r)
                win["men"] -= int(win["men"] * .35 / r)
                win["food"] += lose["food"]
                win["scrap"] += lose["scrap"]
                win["arms"] = min(win["men"], win["arms"] + lose["arms"] // 2)
                self.pool(win["gear"], lose["gear"])
                if lose["goods"]:
                    self.unload(win, lose["goods"])
                self.lighten(win)
                win["food"] = min(win["food"], self.capacity(win))
                if win["owner"]:
                    foe = self.warlord(lose["owner"])["name"] if lose["owner"] else "raiders"
                    self.tell(win, f"Day {self.day}. We met {number(lose['men'], 'men')} of {foe} near "
                                                f"{self.where(win['cell'], win['owner'])} and broke them. {win['men']} of us stand."
                                   + (f" We have {self.list_guns(win['gear'])}." if win["gear"] else ""))
                if win is not p:
                    self.save(win)
                self.gone(lose, "destroyed in the field")
                if lose is p:
                    return True
        return False

    @staticmethod
    def power(men, arms, gunners=0):
        rest = max(0, men - gunners)
        return max(.1, gunners * R.GUN_POWER + rest * (.5 + .8 * min(1, arms / max(1, rest))))

    def strength(self, p):
        """A band's weight in a fight. It costs cartridges."""
        return self.power(p["men"], p["arms"], self.gunners(p["gear"], p["men"], fire=True))

    # -- arrivals ----------------------------------------------------------
    def arrive(self, p):
        if p["kind"] == "raiders":
            return self.raid(p)
        if p["leg"] == "back":
            return self.homecoming(p)
        if p["kind"] == "courier":
            return self.deliver(p)
        self.leg_report(p)
        p["pc"] += 1
        self.next_step(p)

    def next_step(self, p):
        """Work down the slip until something takes time, or they are gone."""
        while p["men"] > 0:
            if p["pc"] >= len(p["plan"]):
                here = self.place(p["cell"])
                if self.leads(p) and here and here["owner"] == p["owner"]:
                    return self.garrison(p, here, guard=False)      # journey's end: this is the seat now
                return self.go_home(p)
            verb, a, n = p["plan"][p["pc"]]
            if verb == R.RETURN:
                return self.go_home(p)
            if verb in (R.GO, R.HEAD):
                path, why, halted = self.plot(p["owner"], p["cell"], verb, a, n, p["boat"], p["ship"])
                if not path:
                    self.tell(p, f"Day {self.day}. {why}")
                    if verb == R.GO:                    # lost; no sense going on
                        return self.go_home(p)
                elif len(path) > 1:
                    p.update(path=path, step=0, progress=0.0, target=path[-1], leg="out",
                             leg_from=self.day - (not self.moving), halted=halted)
                    return
            elif verb in (R.WAIT, R.HOLD, R.DIG):
                here = self.place(p["cell"])
                if verb == R.HOLD and here and here["owner"] == p["owner"]:
                    return self.garrison(p, here)
                p.update(leg="hold", leg_from=self.day, until_day=self.day + max(1, min(n, 120)))
                return
            else:
                {R.DROP: self.do_drop, R.TALK: self.do_talk, R.STORM: self.do_storm,
                 R.RAID: self.do_raid, R.SETTLE: self.do_settle, R.BOARD: self.do_board, R.ARM: self.do_arm, R.OFFER: self.do_offer,
                 R.FOR: lambda p, n: None, R.TRADE: self.do_trade}[verb](p, n)
            p["pc"] += 1

    def plot(self, wid, at, verb, a, n, boat, ship=None):
        """Choose the ground for one leg. Returns (path, why not, what will stop them)."""
        dock = self.one("SELECT cell FROM ship WHERE id=%s", ship)["cell"] if ship else None
        if verb == R.HEAD:
            path, halted = [at], None
            for c in g.march(at, a - 1, min(n or 1, 120) * (5 if ship else 2) + 1):
                if self.terrain(c) == R.SEA and not (
                        ship and (path[-1] == dock or self.terrain(path[-1]) == R.SEA) or not ship and boat and self.paths.shore[c]):
                    halted = "Open water stopped us." if boat else "Water stopped us."
                    break
                path.append(c)
            if len(path) == 1:
                return None, f"Water lies {g.COMPASS[a - 1].lower()} of us. We could not go that way.", None
            return path, "", halted
        k = self.one("SELECT * FROM known WHERE warlord=%s AND h=%s", wid, a)
        if not k:
            return None, "The slip names a place we have never heard of.", None
        if k["cell"] == at:
            return [at], "", None
        if not k["seen"] and g.days(at, k["cell"]) > R.HEARSAY:
            return None, f"Nobody here knows the road to {k['name']}. Someone will have to find it.", None
        path = self.paths.find(at, k["cell"], 2, dock) if ship else \
            self.paths.find(at, k["cell"], 0) or (self.paths.find(at, k["cell"], 1) if boat else None)
        return path, f"There is no way to {k['name']} " + ("from where she lies." if ship else "without a ship." if boat else
                                                         "by land. It would need a boat, or a ship."), None

    def hold_ends(self, p):
        verb = p["plan"][p["pc"]][0]
        t, m = self.survey(p["cell"], p["owner"])
        if verb == R.DIG:
            t = f"We dug for {self.day - p['leg_from']} days and have {int(p['scrap'])} scrap" + (f", and {self.list_guns(p['gear'])}" if p["gear"] else "") + "."
        elif verb == R.HOLD:
            t = f"We held the road {self.day - p['leg_from']} days. {number(p['men'], 'men')} fit. {t}"
        self.tell(p, f"Day {self.day}. {t}", m)
        p["pc"] += 1
        p["leg"] = "out"
        self.next_step(p)

    def leg_report(self, p):
        """Everything seen on the leg just walked."""
        if p["route"]:
            return                                              # the same road, the same as last time
        wid = p["owner"]
        self.visited(p)
        verb, a, n = p["plan"][p["pc"]]
        here = self.place(p["cell"])
        if here and here["owner"] == wid:               # any friend from the seat counts as word from it
            self.x("UPDATE place SET last_word=greatest(last_word,%s) WHERE id=%s", p["sent"], here["id"])
            if not self.leads(p):
                self.collect(wid, here["id"], p["id"])
        old = {k["cell"] for k in self.q("SELECT cell FROM known WHERE warlord=%s AND seen", wid)}
        t, m2 = self.survey(p["cell"], wid)
        in_sight = {m["cell"] for m in m2}
        road, m = self.journey(p, (old if verb == R.GO and p["cell"] in old else set()) | in_sight, p["cell"] in old)
        if verb == R.HEAD:
            walked = self.day - p["leg_from"]
            road = f"{number(walked, 'days')} {g.COMPASS[a - 1].lower()}. {road}" + \
                (f" {p['halted']}" if p["halted"] and p["step"] + 1 >= len(p["path"]) else "")
        self.tell(p, f"Day {self.day}. {road} {t}", m + m2)

    def homecoming(self, p):
        pl, w = self.place(p["cell"]), self.warlord(p["owner"])
        if p["route"] and pl and pl["owner"] == p["owner"]:
            self.x("UPDATE route SET party=NULL, lost=0 WHERE id=%s AND party=%s", p["route"], p["id"])
        if p["kind"] == "band" and not p["route"] and len(p["path"]) > 2:          # the way back may have been a new one
            old = {k["cell"] for k in self.q("SELECT cell FROM known WHERE warlord=%s AND seen", p["owner"])}
            old |= {m["cell"] for r in self.q("SELECT marks FROM report WHERE carrier=%s", p["id"])
                    for m in r["marks"] if m.get("a")}
            _, m = self.journey(p, old)
            if m:
                start = pl["name"] if pl else "home"
                self.tell(p, f"Day {self.day}. Coming home we passed " + ", ".join(
                    f"{q['name']} ({self.way(p['cell'], q['cell'])} of {start})" for q in m) + ".", m)
        wid, lead = p["owner"], w["party"] == p["id"]
        if not pl or pl["owner"] != wid:
            to = self.nearest_own(wid, p["cell"])
            if to is None:
                if lead:
                    return                                      # a warlord with nothing but the people round him
                return self.gone(p, "had nobody left to come home to")
            p["belief"] = to if p["belief"] == p["cell"] or lead else p["belief"]
            return self.reroute(p, to if p["target"] == p["cell"] else p["target"], "back")
        if lead:
            return self.garrison(p, pl, guard=False)
        home = pl["id"] == w["seat"] and not w["party"]
        seeking = p["kind"] == "courier" or p["target"] == p["belief"]
        if not home and seeking and pl["belief"] and pl["belief"] != pl["id"] and p["hops"] < R.MAX_HOPS:
            p["belief"], p["hops"] = pl["belief"], p["hops"] + 1    # "He's not here. Try there."
            self.collect(wid, pl["id"], p["id"])
            self.resupply(p)
            return self.reroute(p, pl["belief"], "back")
        self.absorb(p, pl)
        if home:
            self.read_mail(wid, "carrier", p["id"])
            self.know(wid, "", [dict(kind=W.GONE, num=p["num"])])
        else:                                                   # leave the satchel with the steward
            self.x("UPDATE place SET last_word=greatest(last_word, %s) WHERE id=%s", p["sent"], pl["id"])
            self.x("UPDATE report SET at=%s, carrier=NULL WHERE carrier=%s", pl["id"], p["id"])
            back = f"Day {self.day}. Band {p['num']} is home at {pl['name']}, {number(p['men'], 'men')}." if p["kind"] == "band" else ""
            mark = [dict(kind=W.GONE, num=p["num"])]
            if seeking or p["route"]:                           # trade news can wait for the next man going
                self.know(wid, "" if p["route"] else back, mark, at=pl["id"])
            else:
                self.send_news(wid, pl["id"], back, mark)
        self.x("DELETE FROM party WHERE id=%s", p["id"])
        p["men"] = 0

    def absorb(self, p, pl, guard=False):
        """The party becomes townsfolk again, or guards."""
        if p["goods"]:
            self.stock_add(pl["id"], p["goods"], 1)
        gear = self.pool(self.place(pl["id"])["gear"], p["gear"])
        self.x(f"UPDATE place SET {'guard=guard' if guard else 'pop=pop'}+%s, arms=arms+%s, food=food+%s, scrap=scrap+%s, "
               "horses=horses+%s, gear=%s WHERE id=%s", p["men"], p["arms"], p["food"],
               p["scrap"] + p["carts"] * R.CART_SCRAP, p["men"] if p["mounted"] else 0, json.dumps(gear), pl["id"])

    def take_seat(self, wid, cell):
        """The warlord is under this roof from today. Only this roof knows it."""
        was = self.warlord(wid)["seat"]
        self.x("UPDATE warlord SET seat=%s, party=NULL, rally=NULL WHERE id=%s", cell, wid)
        self.x("UPDATE place SET belief=%s, last_word=%s WHERE id=%s", cell, self.day, cell)
        self.read_mail(wid, "at", cell)
        if was != cell:
            self.know(wid, f"{self.place(cell)['name']} is your seat now. Your other towns do not know it. Tell them.")

    def deliver(self, p):
        """A courier reaches whoever he was sent to."""
        wid, orders = p["owner"], p["orders"] or []
        if p["target_party"]:
            b = self.one("SELECT * FROM party WHERE id=%s", p["target_party"])
            if not b:
                self.know(wid, f"Day {self.day}. I looked for the band where they should have been. "
                               f"I found nobody.", carrier=p["id"])
                return self.go_home(p)
            if b["cell"] != p["cell"]:
                return self.reroute(p, b["cell"], "out")
            b["belief"] = p["belief"]
            if orders:
                self.redirect(b, orders[-1])
            if b["men"] > 0:
                self.save(b)
            self.know(wid, f"Day {self.day}. I found band {b['num']} near {self.where(b['cell'], wid)}: {number(b['men'], 'men')}, "
                           f"{number(b['food'], 'rations')}. They have your {'order' if orders else 'word'}.",
                      [self.mark_party(b, b["origin"])] if b["men"] > 0 else [], p["id"])
            return self.go_home(p)
        pl = self.place(p["cell"])
        if orders and orders[0]["op"] == W.DEAL and orders[0]["what"] == W.ACCEPT:
            return self.shake(p, pl, orders[0]["id"])
        if not pl or pl["owner"] != wid:
            m = [self.mark_place(pl, wid)] if pl else []
            self.know(wid, f"Day {self.day}. {self.where(p['cell'], wid)} is no longer ours. "
                           f"I got away with your letter unread.", m, p["id"])
            return self.go_home(p)
        self.x("UPDATE place SET last_word=%s, belief=%s WHERE id=%s", self.day, p["belief"], pl["id"])
        self.collect(wid, pl["id"], p["id"])
        said, self.pending_marks = [], []
        for o in orders:
            said.append(self.execute(wid, o))
        pl = self.place(p["cell"])
        self.know(wid, f"Day {self.day}. " + self.describe(pl, wid) + " " + " ".join(s for s in said if s),
                  [self.mark_place(pl, wid)] + self.pending_marks, p["id"])
        self.go_home(p)
        self.resupply(p)

    def mark_party(self, b, target=None):
        return dict(kind=W.BAND if b["kind"] == "band" else W.COURIER, num=b["num"], cell=target or b["target"],
                    day=self.day, a=b["men"], b=b["due"],
                    name=self.errand(b))

    @staticmethod
    def errand(b):
        """One word for the clerk's list."""
        if b["kind"] == "courier":
            return "MESSENGER"
        done = {st[0] for st in b["plan"]}
        for v in (R.STORM, R.RAID, R.SETTLE, R.DIG, R.HOLD, R.OFFER, R.TRADE, R.TALK, R.DROP):
            if v in done:
                return {R.OFFER: "ENVOY", R.TRADE: "TRADERS", R.TALK: "ENVOY", R.DROP: "CARAVAN", R.DIG: "DIGGERS", R.HOLD: "GUARD", R.SETTLE: "SETTLERS",
                        R.STORM: "WARBAND", R.RAID: "RAIDERS"}[v]
        return "SCOUT"

    def survey(self, cell, wid):
        """What a pair of eyes sees from one spot. This and the journey below
        are all the geography a warlord ever gets."""
        ring1 = [c for c, _ in g.neighbours(cell)]
        ring2 = {c for k in ring1 for c, _ in g.neighbours(k)}
        near = list({cell, *ring1, *ring2})
        ps = self.q("SELECT * FROM place WHERE id = ANY(%s) ORDER BY id=%s DESC, pop DESC LIMIT 5", near, cell)
        t = self.terrain(cell)
        bits = []
        marks = [self.mark_place(p, wid) if p["id"] == cell else self.glimpse(p, wid)
                 for p in ps if p["id"] == cell or p["owner"] != wid]
        ruin = self.one("SELECT name FROM ruin WHERE cell=%s", cell)
        if ruin:
            bits.append(f"This was {ruin['name']}. It is glass now, and it hums. There is scrap for anyone fool enough.")
        elif not ps or ps[0]["id"] != cell:
            bits.append(f"We stand in {R.TERRAIN[t][0].lower()}. Nobody lives here.")
        for p in ps:
            if p["id"] == cell:
                bits.append(self.describe(p, wid))
            else:
                bits.append(f"{self.way(cell, p['id']).capitalize()}: {p['name']}, " + (
                    "one of ours." if p["owner"] == wid else f"smoke of about {int(round(p['pop'], -1)) or 10} souls."))
        for q in self.q("SELECT * FROM ruin WHERE cell = ANY(%s)", near):
            marks.append(dict(kind=W.RUIN, cell=q["cell"], day=self.day, a=0, b=0, name=q["name"]))
            if q["cell"] != cell:
                bits.append(f"{self.way(cell, q['cell']).capitalize()} the night sky glows. They say it was {q['name']}.")
        for word, kind in (("Water", R.SEA), ("Mountains", R.MOUNT)):
            dirs = sorted({g.bearing(cell, c) for c in ring1 if self.terrain(c) == kind})
            if kind != t and dirs:
                bits.append(f"{word} {'on every side' if len(dirs) > 6 else 'to the ' + ', '.join(g.COMPASS[d].lower() for d in dirs)}.")
        for b in self.q("SELECT * FROM party WHERE cell = ANY(%s) AND men>3 AND owner IS DISTINCT FROM %s LIMIT 3", near, wid):
            who = self.warlord(b["owner"])["name"] if b["owner"] else "no banner"
            bits.append(f"{int(round(b['men'], -1)) or 5} men camped nearby under {who}.")
        return " ".join(bits), marks

    def journey(self, p, old=(), known_road=False):
        """The walk, told as a man would tell it: bearings, marches, ground, and
        the towns he passed. `old` is what the warlord already knows; a road
        everybody knows is not described again."""
        path, wid = p["path"][:p["step"] + 1], p["owner"]
        if len(path) < 2:
            return "", []
        ll = [g.latlon(c) for c in path]

        def bend(i, j):             # the point furthest off the straight line, in cells
            (a, b), k = ll[i], math.cos(math.radians(ll[i][0]))
            f = lambda n: (((ll[n][1] - b + 180) % 360 - 180) * k, ll[n][0] - a)
            ex, ey = f(j)
            size = math.hypot(ex, ey) or 1
            off = [(abs(f(n)[0] * ey - f(n)[1] * ex) / size * g.ROWS / 180, n) for n in range(i + 1, j)]
            return max(off, default=(0, 0))
        cuts = [0, len(path) - 1]
        while len(cuts) < 7:
            worst = max(((*bend(a, b),) for a, b in zip(cuts, cuts[1:])), default=(0, 0))
            if worst[0] < 1.2:
                break
            cuts = sorted(cuts + [worst[1]])
        legs = []
        for a, b in zip(cuts, cuts[1:]):
            seen = [self.terrain(c) for c in path[a + 1:b + 1]]
            top = sorted(set(seen), key=lambda t: -seen.count(t))[:2]
            ground = " and ".join(R.TERRAIN[t][0].lower() for t in top if seen.count(t) * 4 >= len(seen))
            legs.append(f"{self.way(path[a], path[b])} over {ground}")
        start = self.where(path[0], wid)
        out = "" if known_road else f"From {start}: " + ", then ".join(legs) + "."
        mark = start if self.place(path[0]) else "where we set out"
        beside = {}
        for i, c in enumerate(path):
            for k in (c, *(n for n, _ in g.neighbours(c))):
                beside.setdefault(k, i)
        ps = [q for q in self.q("SELECT * FROM place WHERE id = ANY(%s)", list(beside)) if q["id"] not in (path[0], path[-1], *old)]
        ps = sorted(ps, key=lambda q: beside[q["id"]])[:8]
        if ps:
            out += " On the way: " + ", ".join(f"{q['name']} ({self.way(path[0], q['id'])} of {mark})" for q in ps) + "."
        return out, [self.glimpse(q, wid) for q in ps if q["owner"] != wid]

    def visited(self, p):
        """The Long Road counts only if the word gets home."""
        w = self.warlord(p["owner"])
        if w["amb_kind"] == R.ROAD and p["cell"] == w["amb_cell"] and p["sent"] >= w["amb_day"]:
            self.tell(p, "", [dict(kind=99)])

    def do_drop(self, p, n):
        """Unload n rations, or everything beyond two days' worth each."""
        wid, pl = p["owner"], self.place(p["cell"])
        spare = int(max(0, p["food"] - p["men"] * R.BACK_LOAD))
        drop = min(n or spare, spare)
        if pl and pl["owner"] == wid:
            self.x("UPDATE place SET food=food+%s WHERE id=%s", drop, pl["id"])
            p["food"] -= drop
            t, m = f"{number(drop, 'rations')} delivered to {pl['name']}.", [self.mark_place(self.place(pl["id"]), wid)]
        elif pl:
            t, m = f"{pl['name']} is not ours. We kept the food.", [self.mark_place(pl, wid)]
        elif drop < 1 or self.terrain(p["cell"]) == R.SEA:
            t, m = "We had nothing left to bury.", []
        else:
            p["food"] -= drop
            self.x("INSERT INTO depot VALUES (%s,%s,%s) ON CONFLICT (cell, owner) DO UPDATE SET food=depot.food+%s",
                   p["cell"], wid, drop, drop)
            d = self.one("SELECT food FROM depot WHERE cell=%s AND owner=%s", p["cell"], wid)
            known = self.one("SELECT name FROM known WHERE warlord=%s AND cell=%s", wid, p["cell"])
            name = known["name"] if known else \
                f"DEPOT {p['num']}" + "ABCDEFGHIJKL"[sum(st[0] == R.DROP for st in p["plan"][:p["pc"]])]
            m = [dict(kind=W.DEPOT, cell=p["cell"], day=self.day, a=round(d["food"]), name=name)]
            t = f"We buried {number(drop, 'rations')} {self.where(p['cell'], wid)}. We call it {name}. It holds {int(d['food'])}."
        self.tell(p, f"Day {self.day}. {t}", m)

    def do_talk(self, p, n):
        wid, pl = p["owner"], self.place(p["cell"])
        w = self.warlord(wid)
        if not pl:
            t, m = "There is no one here to talk to.", []
        elif pl["owner"] == wid:
            t, m = f"{pl['name']} is already yours.", [self.mark_place(pl, wid)]
        elif pl["owner"]:
            o = self.warlord(pl["owner"])
            words = p["letter"] or "(nothing but a mark)"
            seat = self.place(w["seat"])
            # he can tell them the road he came by, so they can write back
            self.send_news(pl["owner"], pl["id"], f"Day {self.day}. A letter from {w['name']}, brought to {pl['name']} from "
                                                  f"{seat['name']}, {self.way(pl['id'], seat['id'])}: \"{words}\"",
                           [dict(self.mark_place(seat, pl["owner"]), a=0, b=0, road=True)])
            t, m = f"{pl['name']} answers to {o['name']}. They took your letter in.", [self.mark_place(pl, wid)]
        else:
            gift = int(min(n, max(0, p["food"] - p["men"])))
            self.x("UPDATE place SET food=food+%s WHERE id=%s", gift, pl["id"])
            p["food"] -= gift
            fame = self.one("SELECT sum(pop) s FROM place WHERE owner=%s", wid)["s"] or 0
            chance = min(.6, gift / max(1, pl["pop"]) * .12) + min(.25, fame / pl["pop"] * .04) \
                - g.days(w["seat"], pl["id"]) * .015
            if pl["food"] < pl["pop"] * 15:
                chance += .25
            if self.rng.random() < chance:
                self.x("UPDATE place SET owner=%s, last_word=%s, belief=%s WHERE id=%s", wid, self.day, p["belief"], pl["id"])
                pl = self.place(pl["id"])
                self.log(f"{pl['name']} joins {w['name']}", wid)
                t = f"{pl['name']} will take your orders. " + self.describe(pl, wid)
            elif chance < .1:
                t = f"{pl['name']} laughed at us."
            else:
                t = f"{pl['name']} {'took the food and ' if gift else ''}said not yet. More bread might do it."
            m = [self.mark_place(pl, wid)]
        self.tell(p, f"Day {self.day}. {t}", m, urgent=bool(pl and pl["owner"] == wid))

    def fight(self, p, pl):
        """Storm a place. Returns True if the attackers carry it. Both sides burn
        cartridges, and the dead leave their guns where they fell: in the town."""
        militia = int(pl["pop"] * .2) + pl["guard"]
        shooters = self.gunners(pl["gear"], militia, fire=True)
        d = self.power(militia + pl["guard"] * .5, pl["arms"], shooters) * (1 + .2 * pl["walls"])
        r = self.strength(p) * self.rng.uniform(.8, 1.25) / (d * self.rng.uniform(.8, 1.25))
        won = r > 1
        dead = int(p["men"] * min(.8, .4 / r if won else .3 / r))
        fallen = {k: [v[0] * dead // max(1, p["men"]), v[1] * dead // max(1, p["men"])] for k, v in p["gear"].items()}
        for k, v in fallen.items():
            p["gear"][k] = [p["gear"][k][0] - v[0], p["gear"][k][1] - v[1]]
        self.pool(pl["gear"], fallen)
        p["men"] -= dead
        p["arms"] = min(p["arms"], p["men"])
        p["carts"] = min(p["carts"], p["men"])
        self.x("UPDATE place SET pop=pop*%s, guard=%s, arms=arms*%s, gear=%s WHERE id=%s",
               .88 if won else 1 - .08 * min(1, r), 0 if won else int(pl["guard"] * (1 - .5 * min(1, r))),
               .5 if won else .9, json.dumps(self.pool(pl["gear"], {})), pl["id"])
        return won

    def do_storm(self, p, n):
        """Win, and the band becomes the garrison: the slip ends there."""
        wid, pl = p["owner"], self.place(p["cell"])
        if not pl:
            return self.tell(p, f"Day {self.day}. There was nothing here to storm.")
        if pl["owner"] == wid:
            return self.garrison(p, pl)
        w, old, before = self.warlord(wid), pl["owner"], p["men"]
        if self.fight(p, pl):
            self.log(f"{w['name']} takes {pl['name']}", wid)
            self.x("UPDATE place SET owner=%s, last_word=%s, belief=%s WHERE id=%s", wid, self.day, p["belief"], pl["id"])
            self.x("DELETE FROM report WHERE at=%s AND warlord<>%s", pl["id"], wid)
            self.absorb(p, pl, guard=True)
            pl = self.place(pl["id"])
            self.hand_over(p, pl, f"Day {self.day}. {pl['name']} is yours. It cost {before - p['men']} men of {before}. "
                           + self.describe(pl, wid))
            if old:
                self.lost_place(old, pl, w["name"])
        else:
            if old:
                self.send_news(old, pl["id"], f"Day {self.day}. {number(before, 'men')} of {w['name']} stormed "
                                              f"{pl['name']}. We threw them back.")
            if p["men"] <= 0:
                return self.gone(p, "died on the walls")
            self.tell(p, f"Day {self.day}. {pl['name']} threw us back. {p['men']} of {before} left. We are coming home.",
                      [self.mark_place(self.place(pl["id"]), wid)], urgent=True)
            p["pc"] = len(p["plan"])                        # nobody finishes a slip after that

    def lost_place(self, wid, pl, to):
        """A place has fallen. If it was the seat, the warlord runs."""
        w = self.warlord(wid)
        self.x("DELETE FROM party WHERE owner=%s AND kind='courier' AND cell=%s AND leg='back'", wid, pl["id"])
        if pl["id"] != w["seat"] or w["party"]:
            near = self.nearest_own(wid, pl["id"])
            if near and g.days(near, pl["id"]) < 6:
                self.send_news(wid, near, f"Day {self.day}. Smoke over {pl['name']}. They say {to} has it.",
                               [self.mark_place(pl, wid)])
            return
        new = self.nearest_own(wid, pl["id"])
        if new:
            self.x("UPDATE warlord SET renown=greatest(0, renown-25) WHERE id=%s", wid)
            self.know(wid, f"Day {self.day}. {pl['name']} fell to {to}. You ran in the night.",
                      [self.mark_place(pl, wid), self.mark_place(self.place(new), wid)])
            self.take_seat(wid, new)
        else:
            self.finish(wid, f"Day {self.day}. {pl['name']} fell to {to}. There is nowhere left to run.",
                        [self.mark_place(pl, wid)])

    def do_raid(self, p, n):
        wid, pl = p["owner"], self.place(p["cell"])
        if not pl or pl["owner"] == wid:
            return self.tell(p, f"Day {self.day}. There was nothing to raid.")
        before = p["men"]
        won = self.fight(p, dict(pl, walls=pl["walls"] / 2, pop=pl["pop"] * .7))
        if p["men"] <= 0:
            return self.gone(p, "died raiding")
        loot = 0
        if won:
            loot = min(pl["food"] * .6, self.capacity(p) - p["food"])
            sc = min(pl["scrap"] * .5, p["men"] * 2)
            p["food"] += loot
            p["scrap"] += sc
            left = self.place(pl["id"])["gear"]                 # half the guns they can find
            took = {k: [v[0] // 2, v[1] // 2] for k, v in left.items()}
            self.pool(p["gear"], took)
            self.lighten(p)
            p["food"] = min(p["food"], self.capacity(p))
            self.x("UPDATE place SET food=food-%s, scrap=scrap-%s, gear=%s WHERE id=%s", loot, sc,
                   json.dumps(self.pool(left, {k: [-v[0], -v[1]] for k, v in took.items()})), pl["id"])
        if pl["owner"]:
            self.send_news(pl["owner"], pl["id"], f"Day {self.day}. Men of {self.warlord(wid)['name']} hit {pl['name']}. "
                                                  f"{int(loot)} rations gone.")
        self.tell(p, f"Day {self.day}. {pl['name']}: " + (
            f"we have {int(loot)} rations and {int(p['scrap'])} scrap" + (f", {self.list_guns(p['gear'])}" if p["gear"] else "") if won else "they were ready for us")
            + f". {p['men']} of {before} still walking.", [self.mark_place(self.place(pl["id"]), wid)])

    def garrison(self, p, pl, guard=True):
        self.absorb(p, pl, guard)
        self.x("UPDATE place SET last_word=greatest(last_word,%s) WHERE id=%s", p["sent"], pl["id"])
        pl = self.place(pl["id"])
        did = "stand guard at" if guard else "came with you to"
        self.hand_over(p, pl, f"Day {self.day}. {number(p['men'], 'men')} {did} {pl['name']}. " + self.describe(pl, p["owner"]))

    def hand_over(self, p, pl, text):
        """The party ends here. Their satchel goes on to the warlord, if he is
        not the one who just walked in."""
        wid = p["owner"]
        marks = [self.mark_place(pl, wid), dict(kind=W.GONE, num=p["num"])]
        w = self.warlord(wid)
        if w["party"] == p["id"]:
            self.know(wid, text, marks)
            self.take_seat(wid, pl["id"])
        elif pl["id"] == w["seat"] and not w["party"]:
            self.read_mail(wid, "carrier", p["id"])
            self.know(wid, text, marks)
        else:
            self.x("UPDATE report SET at=%s, carrier=NULL WHERE carrier=%s", pl["id"], p["id"])
            self.send_news(wid, pl["id"], text, marks)
        self.x("DELETE FROM party WHERE id=%s", p["id"])
        p["men"] = 0

    def do_board(self, p, n):
        """Take over a ship lying here."""
        here = self.place(p["cell"])
        free = self.ships_at(p["cell"]) if not here or here["owner"] == p["owner"] else []
        if not free:
            return self.tell(p, f"Day {self.day}. There is no ship here for us to take.")
        if p["men"] > R.SHIP_MEN or p["carts"] > R.SHIP_CARTS:
            return self.tell(p, f"Day {self.day}. She will not hold us all: {R.SHIP_MEN} people and {R.SHIP_CARTS} carts at most.")
        p["ship"], p["boat"] = free[0]["id"], 2
        self.x("UPDATE ship SET crew=%s WHERE id=%s", p["id"], p["ship"])
        self.x("UPDATE party SET ship=%s WHERE id=%s", p["ship"], p["id"])
        self.tell(p, f"Day {self.day}. We have the {free[0]['name']}.")

    def do_arm(self, p, n):
        """Hand every gun and cartridge to a town of yours."""
        pl = self.place(p["cell"])
        if not pl or pl["owner"] != p["owner"]:
            return self.tell(p, f"Day {self.day}. This is no place to leave guns. We kept them.")
        what = self.list_guns(p["gear"]) or "nothing"
        self.x("UPDATE place SET gear=%s WHERE id=%s", json.dumps(self.pool(pl["gear"], p["gear"])), pl["id"])
        p["gear"] = {}
        self.tell(p, f"Day {self.day}. We left {what} at {pl['name']}.")

    def scavenging(self, p):
        rate = .8 if self.terrain(p["cell"]) == R.GLASS else .1
        room = p["men"] * 5 + p["carts"] * 40 - p["scrap"]
        p["scrap"] += max(0, min(room, p["men"] * rate * self.rng.uniform(.5, 1.5)))
        ruin = self.one("SELECT * FROM ruin WHERE cell=%s", p["cell"])
        if ruin:                                        # the more there were, the more there are to find
            n = p["men"] * R.GUN_FIND * ruin["per100"] / 100
            n = int(n) + (self.rng.random() < n % 1)
            self.pool(p["gear"], {str(ruin["make"]): [n, n * self.rng.randint(10, 80)]})
            self.lighten(p)

    def do_settle(self, p, n):
        wid = p["owner"]
        if self.place(p["cell"]) or p["men"] < R.SETTLE_MIN or self.terrain(p["cell"]) in (R.GLASS, R.SEA):
            return self.tell(p, f"Day {self.day}. We could not settle {self.where(p['cell'], wid)}. "
                                f"It takes {R.SETTLE_MIN} people and empty ground.")
        name = "".join(ch for ch in (p["letter"] or "").upper() if ch.isalnum() or ch in " -")[:14].strip()
        name = name or f"CAMP {p['num']}"
        self.x("INSERT INTO place (id,name,kind,owner,pop,food,scrap,arms,horses,last_word,belief,gear) "
               "VALUES (%s,%s,'camp',%s,%s,%s,%s,%s,%s,%s,%s,%s)", p["cell"], name, wid, p["men"], p["food"],
               p["scrap"] + p["carts"] * R.CART_SCRAP, p["arms"], p["men"] if p["mounted"] else 0, self.day, p["belief"],
               json.dumps(p["gear"]))
        pl = self.place(p["cell"])
        self.log(f"{name} founded", wid)
        self.hand_over(p, pl, f"Day {self.day}. We raised {name}. " + self.describe(pl, wid))

    # -- trade -------------------------------------------------------------
    @staticmethod
    def say_goods(kind, make, n):
        return f"{int(n)} {R.MAKES[make].capitalize() + ' ' if make else ''}{R.GOODS[kind]}"

    def bargain(self, r, giver):
        """The terms, said to one side or the other."""
        mine = self.say_goods(r["give"], r["give_make"], r["give_n"])
        theirs = self.say_goods(r["want"], r["want_make"], r["want_n"])
        if not giver:
            mine, theirs = theirs, mine
        return f"{mine} for {theirs}, " + (f"every {r['every']} days" if r["every"] else "once")

    def stock(self, pl, kind, make):
        """How much of something a steward would let go."""
        if kind == R.FOOD:
            return int(max(0, pl["food"] - (pl["pop"] + pl["guard"]) * R.KEEP_DAYS))
        if kind in (R.SCRAP, R.ARMS):
            return int(pl["scrap" if kind == R.SCRAP else "arms"])
        return pl["gear"].get(str(make), [0, 0])[kind - R.GUNS]

    def stock_add(self, cell, goods, sign):
        k, n = goods["kind"], int(goods["n"]) * sign
        if k in (R.GUNS, R.ROUNDS):
            gear = self.pool(self.place(cell)["gear"], {str(goods["make"]): [n, 0] if k == R.GUNS else [0, n]})
            self.x("UPDATE place SET gear=%s WHERE id=%s", json.dumps(gear), cell)
        else:
            self.x(f"UPDATE place SET {['', 'food', 'scrap', 'arms'][k]}={['', 'food', 'scrap', 'arms'][k]}+%s WHERE id=%s", n, cell)

    def unload(self, p, goods):
        """Stolen goods go in with a band's own things."""
        k, n = goods["kind"], int(goods["n"])
        if k in (R.GUNS, R.ROUNDS):
            self.pool(p["gear"], {str(goods["make"]): [n, 0] if k == R.GUNS else [0, n]})
        else:
            p[["", "food", "scrap", "arms"][k]] += n

    def do_offer(self, p, n):
        """Put a bargain to whoever rules here."""
        wid, pl, home = p["owner"], self.place(p["cell"]), self.place(p["origin"])
        (_, a, give_n), (_, b, want_n) = p["plan"][p["pc"]:p["pc"] + 2]
        if not pl or not pl["owner"] or pl["owner"] == wid:
            return self.tell(p, f"Day {self.day}. There is no other warlord here to bargain with.")
        if not home or home["owner"] != wid:
            return self.tell(p, f"Day {self.day}. We had no town of ours left to trade from.")
        r = self.one("INSERT INTO route (a,a_town,b,b_town,give,give_make,give_n,want,want_make,want_n,every) "
                     "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *", wid, home["id"], pl["owner"], pl["id"],
                     *W.good(a), give_n, *W.good(b), want_n, a >> 8)
        w = self.warlord(wid)
        said = f' He writes: "{p["letter"]}"' if p["letter"] else ""
        self.send_news(pl["owner"], pl["id"], f"Day {self.day}. {w['name']} offers a bargain. You give {self.bargain(r, False)}. "
                                              f"His caravans would come to {pl['name']} from {home['name']}, "
                                              f"{self.way(pl['id'], home['id'])}.{said} To agree, ACCEPT {r['id']}.",
                       [dict(self.mark_place(home, pl["owner"]), a=0, b=0, road=True), dict(kind=98, route=r["id"])])
        self.tell(p, f"Day {self.day}. We put bargain {r['id']} to {self.warlord(pl['owner'])['name']} at {pl['name']}: "
                     f"{self.bargain(r, True)}. Now we wait for his answer.", [self.mark_place(pl, wid)])

    def deal(self, w, o, away):
        """ACCEPT or END, from the warlord's own hand."""
        wid = w["id"]
        r = self.one("SELECT * FROM route WHERE id=%s AND (a=%s OR b=%s)", o["id"], wid, wid)
        heard = r and (r["a"] == wid or self.one("SELECT 1 FROM report WHERE warlord=%s AND delivered IS NOT NULL AND marks @> %s",
                                                 wid, json.dumps([dict(kind=98, route=r["id"])])))
        if not heard:
            return self.know(wid, f"The clerk knows of no bargain {o['id']}.")
        if o["what"] == W.ACCEPT:
            if r["b"] != wid:
                return self.know(wid, "That was your own offer. It is for him to accept.")
            self.x("UPDATE route SET willing=true WHERE id=%s", r["id"])
            away[("place", None, r["a_town"], r["id"])] = [o]           # his answer has to walk there
            return
        town = r["a_town"] if r["a"] == wid else r["b_town"]
        o["origin"] = town
        if town == w["seat"] and not w["party"]:
            self.know(wid, self.execute(wid, o))
        else:
            away.setdefault(("place", None, town), []).append(o)

    def shake(self, p, pl, rid):
        """The answer reaches the town that made the offer. Now it is a bargain."""
        wid, r = p["owner"], self.one("SELECT * FROM route WHERE id=%s", rid)
        if not pl or pl["owner"] != r["a"]:
            self.know(wid, f"Day {self.day}. {pl['name'] if pl else 'The place'} no longer answers to the man who made that offer.",
                      carrier=p["id"])
        else:
            self.x("UPDATE route SET open=true, next_day=%s WHERE id=%s", self.day + 1, rid)
            self.send_news(r["a"], pl["id"], f"Day {self.day}. {self.warlord(wid)['name']} accepts bargain {rid}. We give "
                                             f"{self.bargain(r, True)}. The first caravan leaves tomorrow.")
            self.know(wid, f"Day {self.day}. They shook hands on bargain {rid} at {pl['name']}. The caravans will come to you.",
                      carrier=p["id"])
        self.go_home(p)

    def caravans(self):
        """Stewards send out what has been agreed."""
        for r in self.q("SELECT * FROM route WHERE open AND next_day<=%s ORDER BY id", self.day):
            pl = self.place(r["a_town"])
            if pl["owner"] != r["a"]:
                self.x("UPDATE route SET open=false WHERE id=%s", r["id"])
                continue
            if r["party"]:
                if self.day <= r["due"] + 5:
                    continue                                    # still out, as far as anyone knows
                lost = r["lost"] + 1
                over = lost >= R.GIVE_UP or not r["every"]
                self.x("UPDATE route SET party=NULL, lost=%s, open=%s WHERE id=%s", lost, not over, r["id"])
                self.send_news(r["a"], pl["id"], f"Day {self.day}. The caravan on bargain {r['id']} has not come back to {pl['name']}. "
                               + ("We will send no more." if over else "We are sending another."))
                if over:
                    continue
            self.send_caravan(r, pl)

    def send_caravan(self, r, pl):
        n = min(r["give_n"], self.stock(pl, r["give"], r["give_make"]))
        h = self.one("SELECT h FROM known WHERE warlord=%s AND cell=%s", r["a"], r["b_town"])
        path = self.paths.find(pl["id"], r["b_town"], 0) or self.paths.find(pl["id"], r["b_town"], 1)
        heavy = max(n * R.GOODS_WEIGHT[r["give"]], r["want_n"] * R.GOODS_WEIGHT[r["want"]] * n / r["give_n"])
        days = self.paths.cost(path, 1) / R.SPEED_CART if path else 0
        # each cart needs a man, and the men must eat out and back
        carts = max(1, math.ceil((heavy + 4 * days) / max(5, R.CART_LOAD - 2 * days)))
        men = carts + 2
        why = "there is no road" if not path or not h else \
            "we have too little to send" if n * 2 < r["give_n"] else \
            "we cannot spare the people" if men > pl["pop"] * .3 else \
            "we have not the scrap for carts" if carts * R.CART_SCRAP > pl["scrap"] + (0 if r["give"] != R.SCRAP else -n) else ""
        if carts > 200:
            why = "it is more than people can haul"
        if why:
            self.x("UPDATE route SET next_day=%s, open=%s WHERE id=%s", self.day + max(5, r["every"]), bool(r["every"]), r["id"])
            return self.send_news(r["a"], pl["id"], f"Day {self.day}. No caravan left {pl['name']} on bargain {r['id']}: {why}.")
        goods = dict(kind=r["give"], make=r["give_make"], n=n)
        self.stock_add(pl["id"], goods, -1)
        pl = self.place(pl["id"])
        food = min(pl["food"], men * min(2 * days + 2, R.BACK_LOAD + carts * R.CART_LOAD / men))
        p = self.launch(r["a"], "band", pl["id"], r["b_town"], path=path, boat=1, men=men, carts=carts, food=food, route=r["id"],
                        goods=goods, plan=[[R.GO, h["h"], 0], [R.TRADE, 0, 0], [R.RETURN, 0, 0]], belief=pl["belief"] or pl["id"],
                        due=self.day + math.ceil(2.6 * days) + 3)
        self.x("UPDATE place SET pop=pop-%s, food=food-%s, scrap=scrap-%s WHERE id=%s", men, food, carts * R.CART_SCRAP, pl["id"])
        self.x("UPDATE route SET party=%s, due=%s, next_day=%s WHERE id=%s", p["id"], p["due"], self.day + max(1, r["every"]), r["id"])
        w = self.warlord(r["a"])
        if pl["id"] == w["seat"] and not w["party"]:
            self.know(r["a"], "", [self.mark_party(p)])

    def do_trade(self, p, n):
        """The caravan is at the other man's gate."""
        r, pl = self.one("SELECT * FROM route WHERE id=%s", p["route"]), self.place(p["cell"])
        if not pl or pl["owner"] != r["b"] or not r["willing"]:
            self.x("UPDATE route SET open=false WHERE id=%s", r["id"])
            return self.tell(p, f"Day {self.day}. {pl['name'] if pl else 'The place'} would not trade with us. Bargain {r['id']} is over.")
        gave = p["goods"]
        got = min(self.stock(pl, r["want"], r["want_make"]), int(r["want_n"] * gave["n"] / r["give_n"]))
        self.stock_add(pl["id"], gave, 1)
        p["goods"] = dict(kind=r["want"], make=r["want_make"], n=got) if got else None
        if got:
            self.stock_add(pl["id"], p["goods"], -1)
        if not r["every"]:
            self.x("UPDATE route SET open=false WHERE id=%s", r["id"])
        a, b = self.say_goods(**gave), self.say_goods(r["want"], r["want_make"], got)
        short = " It is less than was agreed." if got < int(r["want_n"] * gave["n"] / r["give_n"]) else ""
        self.tell(p, f"Day {self.day}. Bargain {r['id']}: we left {a} at {pl['name']} and are bringing {b}.{short}")
        w = self.warlord(r["b"])
        here = pl["id"] == w["seat"] and not w["party"]
        self.know(r["b"], f"Day {self.day}. Bargain {r['id']}: a caravan brought {a} to {pl['name']} and took {b}.{short}",
                  at=None if here else pl["id"])

    # -- raiders -----------------------------------------------------------
    def raiders(self):
        for pl in self.q("SELECT * FROM place WHERE owner IS NOT NULL"):
            if self.rng.random() > .012:
                continue
            c = pl["id"]
            for _ in range(self.rng.randint(4, 9)):
                c = self.rng.choice([k for k, _ in g.neighbours(c) if self.terrain(k) not in (R.SEA, R.GLASS)] or [c])
            if c != pl["id"] and not self.place(c):
                men = self.rng.randint(8, 45)
                self.launch(None, "raiders", c, pl["id"], men=men, arms=men // 2, food=men * 12.0,
                            gear=seed_guns(self.rng, men, pl["per100"], pl["make"]))

    def raid(self, p):
        pl = self.place(p["cell"])
        if not pl:
            return self.gone(p)
        before = p["men"]
        won = self.fight(p, dict(pl, pop=pl["pop"] * .6))
        loot = int(min(pl["food"] * .3, before * 15)) if won else 0
        self.x("UPDATE place SET food=greatest(0, food-%s) WHERE id=%s", loot, pl["id"])
        if pl["owner"]:
            now = self.place(pl["id"])
            self.send_news(pl["owner"], pl["id"], f"Day {self.day}. {before} raiders came to {pl['name']}. " + (
                f"They took {loot} rations and burned the rest of the day. " if won else "We beat them off. ")
                + self.describe(now, pl["owner"]), [self.mark_place(now, pl["owner"])])
        self.gone(p)

    # -- orders ------------------------------------------------------------
    def execute(self, wid, o):
        """Carry out one order at the place it was addressed to. Returns the
        steward's answer, in words."""
        w, pl = self.warlord(wid), self.place(o["origin"])
        if o["op"] == W.WORK:
            f, s, c, b = o["work"]
            self.x("UPDATE place SET work_farm=%s, work_scav=%s, work_craft=%s, work_build=%s WHERE id=%s",
                   f, s, c, b, pl["id"])
            return f"{pl['name']} now sets {f} in ten to the fields, {s} to scrap, {c} to arms, {b} to walls."
        if o["op"] == W.DEAL:
            r = self.one("SELECT * FROM route WHERE id=%s", o["id"])
            side = "open" if r["a"] == wid and pl["id"] == r["a_town"] else "willing"
            self.x(f"UPDATE route SET {side}=false WHERE id=%s", r["id"])
            return f"{pl['name']} will trade no more on bargain {r['id']}."
        plan, men, boat = o["steps"], max(1, o["men"]), int(bool(o["flags"] & W.F_BOAT))
        fighters = any(st[0] in (R.STORM, R.RAID, R.HOLD) for st in plan)
        from_guard = min(pl["guard"], men) if fighters else 0
        if men - from_guard > pl["pop"] * .5:
            return f"{pl['name']} cannot spare {men} people."
        lead, ship = bool(o["flags"] & W.F_LEAD), None
        if lead and (pl["id"] != w["seat"] or w["party"]):
            return "You can only ride out from where you are."
        if o["flags"] & W.F_SHIP:
            free = self.ships_at(pl["id"])
            if not free:
                return f"There is no ship at {pl['name']}."
            if men > R.SHIP_MEN or o["carts"] > R.SHIP_CARTS:
                return f"The {free[0]['name']} holds {R.SHIP_MEN} people and {R.SHIP_CARTS} carts. Nobody moved."
            ship, boat = free[0]["id"], 2
        verb, a, n = plan[0]
        if verb not in (R.GO, R.HEAD):
            return "The slip must begin with GO or HEAD. Nobody moved."
        path, why, halted = self.plot(wid, pl["id"], verb, a, n, boat, ship)
        if path and len(path) < 2:                      # GO to where they already stand
            if len(plan) < 2 or plan[1][0] not in (R.GO, R.HEAD):
                return "They are already there. Nobody moved."
            plan = plan[1:]
            path, why, halted = self.plot(wid, pl["id"], *plan[0], boat, ship)
        if not path:
            return why + " Nobody left."
        carts = min(o["carts"], men, int(pl["scrap"] // R.CART_SCRAP))
        arms = min(o["arms"], men, int(pl["arms"]))
        mounted = bool(o["flags"] & W.F_HORSE and pl["horses"] >= men and not carts)
        gear, note = self.issue(pl, o, men, carts)
        iron = self.weight(gear, men)
        room = max(0, carts * R.CART_LOAD - iron)
        extra = min(o["cargo"], room + men * (R.BACK_MAX - R.BACK_LOAD))        # carts first, then backs
        food = min(pl["food"], men * R.BACK_LOAD + extra)
        pack = R.BACK_LOAD + math.ceil(max(0, extra - room) / men)
        belief = pl["belief"] or w["seat"]
        if lead:                                        # he tells his steward where he may be found
            belief = pl["id"]
            goes = [self.cell_of(wid, st[1]) for st in plan if st[0] == R.GO]
            if goes and plan[-1][0] != R.RETURN:
                own = self.one("SELECT 1 FROM known WHERE warlord=%s AND cell=%s AND ours", wid, goes[-1])
                belief = goes[-1] if own else belief
        due = self.guess(wid, pl["id"], plan, dict(men=men, carts=carts, mounted=mounted, food=food, ship=ship, gear=gear))
        p = self.launch(wid, "band", pl["id"], path[-1], path=path, halted=halted, boat=boat, plan=plan, men=men, arms=arms,
                        carts=carts, food=food, mounted=mounted, letter=o["text"] or None, due=due,
                        gear=gear, ship=ship, belief=belief, pack=pack)
        self.x("UPDATE place SET pop=pop-%s, guard=guard-%s, arms=arms-%s, food=food-%s, scrap=scrap-%s, horses=horses-%s "
               "WHERE id=%s", men - from_guard, from_guard, arms, food, carts * R.CART_SCRAP,
               men if mounted else 0, pl["id"])
        self.x("UPDATE place SET gear=%s WHERE id=%s",
               json.dumps(self.pool(pl["gear"], {k: [-v[0], -v[1]] for k, v in gear.items()})), pl["id"])
        if ship:
            self.x("UPDATE ship SET crew=%s WHERE id=%s", p["id"], ship)
            note += f" They have the {free[0]['name']}."
        if gear:
            note += f" They carry {self.list_guns(gear)}."
        if lead:
            self.x("UPDATE warlord SET party=%s, rally=%s WHERE id=%s", p["id"], belief, wid)
            self.x("UPDATE place SET belief=%s WHERE id=%s", belief, pl["id"])
            note += f" You ride with them. BAND {p['num']} is how you give orders on the road."
        if o["flags"] & W.F_HORSE and not mounted:
            note += " There were not horses enough, so they walk."
        if pack > R.BACK_LOAD:
            note += f" {'Each' if men > 1 else 'He'} has {pack} days' food on {'the' if men > 1 else 'his'} back and will be slow until it is eaten."
        if food < men * R.BACK_LOAD + o["cargo"]:
            note += f" They could take only {int(food)} rations: " + \
                ("the store is bare." if food == pl["food"] else f"{R.BACK_MAX} days' food is all a back will bear.")
        ends = plan[-1][0]
        word = "word" if ends in (R.STORM, R.SETTLE, R.HOLD) else "them" if men > 1 else "him"
        text = (f"{self.errand(p).capitalize()} {p['num']} left {pl['name']}, {number(men, 'men') if men > 1 else 'one man'} with "
                f"{number(food, 'rations')}. Look for {word} about day {due}.{note}")
        m = dict(self.mark_party(p), cell=self.cell_of(wid, plan[0][1]) if plan[0][0] == R.GO else pl["id"])
        if pl["id"] == w["seat"] and not w["party"]:
            self.know(wid, "", [m])
        else:
            self.pending_marks.append(m)
        return text

    def issue(self, pl, o, men, carts):
        """Hand out guns and cartridges of one make. Returns (gear, what to say)."""
        if not o["guns"] and not o["rounds"]:
            return {}, ""
        k = str(o["make"]) if o["make"] else \
            max(pl["gear"], key=lambda k: (min(pl["gear"][k][0], pl["gear"][k][1] // R.ROUNDS_A_FIGHT), pl["gear"][k][0]), default=None)
        have = pl["gear"].get(k, [0, 0]) if k else [0, 0]
        got = {k: [min(o["guns"], have[0]), min(o["rounds"], have[1])]} if k else {}
        self.lighten(crew := dict(men=men, carts=carts, gear=got, cell=pl["id"]))
        got, note = crew["gear"], ""
        v = got.get(k, [0, 0])
        if v[0] < o["guns"] or v[1] < o["rounds"]:
            note = " That is fewer guns or rounds than you asked for: " + (
                "it is all they could carry." if v[0] < min(o["guns"], have[0]) or v[1] < min(o["rounds"], have[1])
                else f"there were no more of that make at {pl['name']}.")
        return got, note

    def guess(self, wid, at, plan, p):
        """When the clerk expects them, worked out from the slip alone. It must
        not lean on what only the server knows about unwalked ground."""
        home, pace, road, idle = at, 3 / 10 if p.get("ship") else 10 / self.speed(p), 0.0, 0
        for verb, a, n in plan:
            if verb == R.RETURN:
                break
            if verb == R.GO:
                c = self.cell_of(wid, a)
                if c:
                    road += g.days(at, c) * 1.3 * pace
                    at = c
            elif verb == R.HEAD:
                n = max(1, min(n, 120))
                road += n
                at = (g.march(at, a - 1, math.ceil(n / pace)) or [at])[-1]
            elif verb in (R.WAIT, R.HOLD, R.DIG):
                idle += max(1, min(n, 120))
        road += g.days(at, home) * 1.3 * pace
        fed = p["food"] / p["men"]
        return self.day + math.ceil(road + idle + max(0, road + idle - fed) * .7) + 1

    def redirect(self, b, o):
        """A band in the field gets a new slip."""
        b.update(plan=o["steps"], pc=0, leg="out")
        if self.leads(b):                               # tell the messengers he sends where to look for him next
            goes = [self.cell_of(b["owner"], st[1]) for st in b["plan"] if st[0] == R.GO]
            if goes and b["plan"][-1][0] != R.RETURN and \
                    self.one("SELECT 1 FROM known WHERE warlord=%s AND cell=%s AND ours", b["owner"], goes[-1]):
                b["belief"] = goes[-1]
                self.x("UPDATE warlord SET rally=%s WHERE id=%s", goes[-1], b["owner"])
        b["due"] = self.guess(b["owner"], b["cell"], b["plan"], b)
        self.next_step(b)

    def ambition(self, w, o):
        wid, k, n, t = w["id"], o["kind"], o["n"], None
        if k in (R.ROAD, R.THRONE):                 # any name out of the old world will do
            hits = self.q("SELECT id cell, name FROM place WHERE name=%s UNION SELECT cell, name FROM ruin WHERE name=%s",
                          *[o["name"].upper().strip()] * 2)
            if not hits:
                return self.know(wid, f"Nobody here has ever heard of {o['name'] or 'such a place'}.")
            hit = min(hits, key=lambda h: g.days(w["seat"], h["cell"]))
            t = hit["cell"]
        have = self.one("SELECT count(*) c, coalesce(sum(pop),0) s FROM place WHERE owner=%s", wid)
        prize = 0
        if k == R.BREAD and n >= have["s"] * 1.25:
            prize = int((n - have["s"]) / 10)
            say = f"to feed {n} souls, with twenty days in store"
        elif k == R.CROWN and n > have["c"]:
            prize = min(5000, 15 * sum(range(have["c"], min(n, 3000))))
            say = f"to hold {n} places"
        elif t:
            d = g.days(w["seat"], t)
            if d >= 5 and (k == R.ROAD or self.place(t)):
                prize = int(d * (5 if k == R.ROAD else 12))
                say = f"to send a man to {hit['name']} and have him come home" if k == R.ROAD \
                    else f"to rule {hit['name']}"
        if not prize:
            return self.know(wid, "That is no ambition. Reach further.")
        lost = 20 if w["amb_kind"] else 0
        self.x("UPDATE warlord SET amb_kind=%s, amb_n=%s, amb_cell=%s, amb_prize=%s, amb_day=%s, renown=greatest(0,renown-%s) "
               "WHERE id=%s", k, min(n, 65535), t if k in (R.ROAD, R.THRONE) else None, prize, self.day, lost, wid)
        self.know(wid, f"Your ambition is {say}. It is worth {prize} renown." +
                  (f" The old people say {hit['name']} lies {g.COMPASS[g.bearing(w['seat'], t)].lower()}." if t else "") +
                  (" Men noticed you gave up the last one." if lost else ""),
                  [dict(kind=W.FREE, cell=t, day=self.day, a=0, b=0, name=hit["name"])] if t else [])

    def progress(self, w):
        """How far along, on the same scale as amb_n."""
        k, wid = w["amb_kind"], w["id"]
        if k == R.BREAD:
            return int(self.one("SELECT coalesce(sum(pop),0) s FROM place WHERE owner=%s AND food >= 20*pop", wid)["s"])
        if k == R.CROWN:
            return self.one("SELECT count(*) c FROM place WHERE owner=%s", wid)["c"]
        if k == R.ROAD:
            return int(bool(self.one("SELECT 1 FROM report WHERE warlord=%s AND delivered>=%s AND marks @> '[{\"kind\":99}]'",
                                     wid, w["amb_day"])))
        if k == R.THRONE:
            return self.one("SELECT count(*) c FROM place WHERE owner=%s AND id=%s", wid, w["amb_cell"])["c"]
        return 0

    def ambitions(self):
        for w in self.q("SELECT * FROM warlord WHERE alive AND amb_kind>0"):
            if self.progress(w) >= (w["amb_n"] if w["amb_kind"] in (R.BREAD, R.CROWN) else 1):
                self.x("UPDATE warlord SET renown=renown+%s, amb_kind=0, amb_n=0, amb_cell=NULL WHERE id=%s",
                       w["amb_prize"], w["id"])
                self.log(f"{w['name']} achieves {R.AMBITIONS[w['amb_kind']]}", w["id"])
                self.know(w["id"], f"Day {self.day}. It is done, and people are saying your name. "
                                   f"{w['amb_prize']} renown. What next?")

    def take_orders(self):
        """Break open the day's mail. Orders for the seat are obeyed at once;
        anything else goes in somebody's satchel, one man per destination."""
        for row in self.q("SELECT * FROM orders WHERE done_day IS NULL ORDER BY warlord, seq"):
            w = self.warlord(row["warlord"])
            self.x("UPDATE orders SET done_day=%s WHERE id=%s", self.day, row["id"])
            if not w["alive"]:
                continue
            wid, away = w["id"], {}
            for o in row["body"]:
                if "origin" in o:
                    o["origin"] = self.cell_of(wid, o["origin"])
                self.pending_marks = []
                if o["op"] == W.AMBITION:
                    self.ambition(self.warlord(wid), o)
                elif o["op"] == W.DEAL:
                    self.deal(w, o, away)
                elif o["op"] == W.SPREAD:
                    self.spread(wid, self.packed([o]))
                elif o["op"] == W.RECALL and w["party"] and o["num"] == self.party(w["party"])["num"]:
                    b = self.party(w["party"])
                    self.redirect(b, o)
                    if b["men"] > 0:
                        self.save(b)
                    self.know(wid, "They turn where you point.")
                    w = self.warlord(wid)
                elif o["op"] == W.RECALL:
                    b = self.one("SELECT * FROM party WHERE owner=%s AND num=%s AND kind='band'", wid, o["num"])
                    e = self.one("SELECT * FROM expected WHERE warlord=%s AND num=%s", wid, o["num"])
                    if b:
                        away.setdefault(("band", b["id"], b["cell"]), []).append(o)
                    elif e:                             # dead, but the seat does not know that
                        away.setdefault(("band", -1, e["cell"]), []).append(o)
                    else:   # he can only be told what the seat could know
                        self.know(wid, f"Nobody here knows where band {o['num']} is.")
                else:
                    pl = self.place(o["origin"])
                    known = pl and self.one("SELECT 1 FROM known WHERE warlord=%s AND cell=%s AND ours", wid, pl["id"])
                    if not pl:
                        self.know(wid, "Only a town can send people out or set hands to work. On the road you have only the "
                                       "band you ride with.")
                    elif pl["id"] == w["seat"] and not w["party"]:
                        self.know(wid, self.execute(wid, o))
                        w = self.warlord(wid)
                    elif known:
                        away.setdefault(("place", None, pl["id"]), []).append(o)
                    else:
                        self.know(wid, "One order was for a place that has never been yours. The clerk burned it.")
            for (what, pid, cell, *_), os_ in away.items():
                ride = any(o["flags"] & W.F_RIDER for o in os_)
                c = self.dispatch(w, cell, rider=ride, orders=os_, target_party=pid, pack=self.packed(os_))
                if c:
                    where = self.where(cell, wid) if what == "place" else f"band {os_[0]['num']}"
                    m = self.mark_party(c)
                    if what != "place":
                        m["cell"] = w["seat"]           # do not give away where the band is
                    self.know(wid, f"A {'rider' if c['mounted'] else 'messenger'} left with your word for {where}. "
                                   f"Look for him about day {c['due']}.", [m])
                else:
                    self.know(wid, "There was no one to carry your word, or no way to get there.")

    @staticmethod
    def packed(os_):
        return R.BACK_LOAD + max(o["flags"] >> W.PACK_SHIFT for o in os_)

    def party(self, pid):
        return self.one("SELECT * FROM party WHERE id=%s", pid)

    def dispatch(self, w, cell, rider=False, **kw):
        """The warlord sends a man, from his seat or from the roadside."""
        if not w["party"]:
            return self.courier(w["id"], w["seat"], cell, rider=rider, belief=w["seat"], **kw)
        b = self.party(w["party"])
        c = self.runner(b, cell, belief=w["rally"] or w["seat"], **kw)
        self.save(b)
        return c

    def spread(self, wid, pack=R.BACK_LOAD):
        """Tell every town and band where he is to be found."""
        w, sent = self.warlord(wid), 0
        here = self.party(w["party"])["cell"] if w["party"] else w["seat"]
        for k in self.q("SELECT cell FROM known WHERE warlord=%s AND ours AND cell<>%s ORDER BY h", wid, here):
            c = self.dispatch(self.warlord(wid), k["cell"], orders=[], pack=pack)
            if c:
                sent += 1
                self.know(wid, "", [self.mark_party(c)])
        for e in self.q("SELECT * FROM expected WHERE warlord=%s AND name<>'MESSENGER' ORDER BY num", wid):
            b = self.one("SELECT * FROM party WHERE owner=%s AND num=%s AND kind='band'", wid, e["num"])
            if b and b["id"] == w["party"]:
                continue
            c = self.dispatch(self.warlord(wid), b["cell"] if b else e["cell"], orders=[], target_party=b["id"] if b else -1, pack=pack)
            if c:
                sent += 1
                self.know(wid, "", [dict(self.mark_party(c), cell=w["seat"])])
        at = self.where(w["rally"] or w["seat"], wid)
        self.know(wid, f"{number(sent, 'messengers')} left to say you can be found at {at}." if sent else
                  "There was nobody to tell, or nobody to send.")

    # -- the turn ----------------------------------------------------------
    def turn(self):
        """One day. Call inside a transaction."""
        self.day += 1
        self.rng = random.Random(f"{self.seed}/{self.day}")
        self.x("UPDATE meta SET v=%s WHERE k='day'", str(self.day))
        self.moving = False
        self.take_orders()
        self.db.execute(ECONOMY, {"day": self.day})
        self.x("UPDATE place SET last_word=%s WHERE id IN (SELECT seat FROM warlord WHERE alive AND party IS NULL)", self.day)
        self.x("UPDATE depot SET food=food*0.99")
        self.x("DELETE FROM depot WHERE food<1")
        self.loyalty()
        self.raiders()
        self.caravans()
        self.moving = True
        for r in self.q("SELECT id FROM party ORDER BY id"):
            p = self.one("SELECT * FROM party WHERE id=%s", r["id"])
            if not p:
                continue
            if p["target_party"] and p["leg"] == "out":         # chase a moving band
                b = self.one("SELECT cell FROM party WHERE id=%s", p["target_party"])
                if b and b["cell"] != p["target"]:
                    self.reroute(p, b["cell"], "out")
            if p["leg"] == "hold":
                self.travel(p)
                if p["men"] > 0:
                    if p["plan"][p["pc"]][0] == R.DIG:
                        self.scavenging(p)
                    if self.day >= p["until_day"]:
                        self.hold_ends(p)
            else:
                self.travel(p)
            if p["men"] > 0:
                self.save(p)
        self.empty_places()
        self.ambitions()
        self.watch_the_road()

    def watch_the_road(self):
        """Keep the clerk's list of who is due home."""
        for r in self.q("SELECT warlord, marks FROM report WHERE delivered=%s ORDER BY seen, id", self.day):
            for m in r["marks"]:
                if m["kind"] in (W.BAND, W.COURIER):
                    self.x("INSERT INTO expected VALUES (%s,%s,%s,%s,%s) ON CONFLICT (warlord,num) DO UPDATE "
                           "SET due=excluded.due, cell=excluded.cell, name=excluded.name",
                           r["warlord"], m["num"], m["b"], m["cell"], m["name"])
        for r in self.q("SELECT warlord, marks FROM report WHERE delivered=%s", self.day):
            for m in r["marks"]:
                if m["kind"] == W.GONE:
                    self.x("DELETE FROM expected WHERE warlord=%s AND num=%s", r["warlord"], m["num"])
        for e in self.q("SELECT * FROM expected WHERE due+5=%s", self.day):
            self.know(e["warlord"], f"No sign of {e['name'].lower()} {e['num']}. They were due on day {e['due']}.")
        for e in self.q("DELETE FROM expected WHERE due+40<%s RETURNING *", self.day):
            self.know(e["warlord"], f"The clerk has struck {e['name'].lower()} {e['num']} from the list.",
                      [dict(kind=W.GONE, num=e["num"])])

    def loyalty(self):
        for pl in self.q("SELECT p.* FROM place p JOIN warlord w ON w.id=p.owner WHERE (p.id<>w.seat OR w.party IS NOT NULL) AND "
                         "p.last_word IN (%s,%s)", self.day - R.GRUMBLE_AT, self.day - R.BREAK_AT):
            if self.day - pl["last_word"] == R.GRUMBLE_AT:
                self.send_news(pl["owner"], pl["id"], f"Day {self.day}. No word from you in {R.GRUMBLE_AT} days. Some here ask if "
                                                      f"you are dead. " + self.describe(pl, pl["owner"]),
                               [self.mark_place(pl, pl["owner"])])
            else:
                self.x("UPDATE place SET owner=NULL WHERE id=%s", pl["id"])
                self.log(f"{pl['name']} breaks away", pl["owner"])
                free = dict(pl, owner=None)
                self.send_news(pl["owner"], pl["id"], f"Day {self.day}. {pl['name']} has stopped waiting for you. They answer "
                                                      f"to no one now. I am the last who will walk to you.",
                               [self.mark_place(free, pl["owner"])])

    def empty_places(self):
        for pl in self.q("SELECT * FROM place WHERE owner IS NOT NULL AND pop<5"):
            self.x("UPDATE place SET owner=NULL, pop=greatest(pop,5) WHERE id=%s", pl["id"])
            self.lost_place(pl["owner"], dict(pl, owner=None), "hunger")

    # -- joining -----------------------------------------------------------
    def playtest(self):
        """None in a normal world. While testing, the town to gather round, or ''."""
        r = self.one("SELECT v FROM meta WHERE k='playtest'")
        return r and r["v"]

    def beside(self, taken, spots):
        """A town a few days' walk from the others, keeping the whole group tight."""
        low, high = R.PLAYTEST_APART
        for reach in (high, high * 2):
            near = [(sum(g.days(s, t) for t in taken), s) for s in spots
                    if taken and low <= min(g.days(s, t) for t in taken) <= reach]
            for _, s in sorted(near):
                t = min(taken, key=lambda t: g.days(s, t))
                path = self.paths.find(s, t, 0)                 # and a road there, not a strait
                if path and self.paths.cost(path) <= reach * 20:
                    return s
        return None

    def enrol(self, name, email, near=None):
        """Seat a new warlord. Returns the warlord row."""
        name = "".join(c for c in name.upper() if c.isalnum() or c in " .'-").strip()[:16] or "NOBODY"
        taken = [r["seat"] for r in self.q("SELECT seat FROM warlord WHERE alive")]
        spots = self.q("SELECT p.id, p.name FROM place p JOIN cell c USING (id) WHERE owner IS NULL AND kind='town' "
                       "AND c.terrain IN (1,2,3,5) AND abs(c.lat)<58 ORDER BY p.id")
        ids = {r["id"] for r in self.q("SELECT id FROM place")}

        def neighbours(cell):
            ring = {cell}
            for _ in range(5):
                ring |= {k for c in ring for k, _d in g.neighbours(c) if self.terrain(k) != R.SEA}
            return len(ring & ids) - 1
        rng = random.Random(f"{self.seed}/{email}/{self.day}")
        far = lambda c, lim: all(g.days(c, t) >= lim for t in taken)
        pick, test = None, self.playtest()
        if test is not None:
            pick = self.beside(taken, [s["id"] for s in spots])
            near = near if pick is None and not test else test      # NEAR counts only for the first in
        if near and pick is None:
            near = near.upper().strip()
            hits = self.q("SELECT id FROM place WHERE name=%s ORDER BY pop DESC", near) or \
                self.q("SELECT cell id FROM ruin WHERE name=%s", near) or \
                self.q("SELECT id FROM place WHERE name LIKE %s ORDER BY pop DESC", near.replace("%", "") + "%")
            if hits:
                order = sorted(spots, key=lambda s: g.days(s["id"], hits[0]["id"]))
                pick = next((s["id"] for s in order if far(s["id"], 8)), None)
        if pick is None:
            # within a season's reach of somebody, but not on their doorstep
            pool = [s["id"] for s in spots if far(s["id"], 12) and
                    (not taken or min(g.days(s["id"], t) for t in taken) <= 40)] or [s["id"] for s in spots]
            rng.shuffle(pool)
            pick = max(pool[:60], key=neighbours)
        key = secrets.token_bytes(16)
        wid = self.one("INSERT INTO warlord (name,email,key,seat,joined,last_order_day) VALUES (%s,%s,%s,%s,%s,%s) RETURNING id",
                       name, email, key, pick, self.day, self.day)["id"]
        key = (wid & 0xFFFF).to_bytes(2, "little") + key[2:]
        s = R.START
        self.x("UPDATE warlord SET key=%s WHERE id=%s", key, wid)
        old = self.place(pick)
        gear = self.pool(seed_guns(rng, max(0, s["pop"] - old["pop"]), old["per100"], old["make"]), old["gear"])
        self.x("UPDATE place SET belief=id, gear=%s, owner=%s, pop=%s, food=%s, scrap=%s, arms=%s, horses=%s, walls=greatest(walls,%s), "
               "last_word=%s WHERE id=%s", json.dumps(gear), wid, s["pop"], s["food"], s["scrap"], s["arms"], s["horses"], s["walls"], self.day, pick)
        pl = self.place(pick)
        ring = {pick}
        for _ in range(4):
            ring |= {k for c in ring for k, _d in g.neighbours(c)}
        around = self.q("SELECT * FROM place WHERE id = ANY(%s) AND id<>%s", list(ring), pick)
        around = sorted(around, key=lambda r: g.days(r["id"], pick))[:3]
        banner = ""
        if test is not None and taken:                          # testers should find each other without weeks of scouting
            rival = self.place(min(taken, key=lambda t: g.days(t, pick)))
            around = [a for a in around if a["id"] != rival["id"]][:2] + [rival]
            banner = f" They say {self.warlord(rival['owner'])['name']} has raised a banner at {rival['name']}." if rival["owner"] else ""
        self.log(f"{name} rises at {pl['name']}", wid)
        self.know(wid, f"Day {self.day}. {pl['name']} is yours, {name}. The wires are dead and the maps burned with the rest. "
                       f"A man walks a march a day on open ground and carries two days' food. Everything else follows from that."
                  + (" Old people remember " + ", ".join(f"{a['name']}, somewhere {g.COMPASS[g.bearing(pick, a['id'])].lower()}"
                                                         for a in around) + "." if around else "") + banner,
                  [self.mark_place(pl, wid)] + [dict(self.mark_place(a, wid), a=0, b=0) for a in around])
        return self.warlord(wid)

    # -- the satchel -------------------------------------------------------
    def satchels(self, w):
        """Pack everything that reached the warlord into coded messages. The
        plain form is kept, so a lost one can be sent again."""
        rows = self.q("SELECT * FROM report WHERE warlord=%s AND delivered IS NOT NULL AND NOT mailed ORDER BY seen, id", w["id"])
        lead = self.party(w["party"]) if w["party"] else None
        if lead:                                        # on the road the books are what is around the fire
            seat = dict(id=None, pop=lead["men"], food=lead["food"], scrap=lead["scrap"], arms=lead["arms"], gear=lead["gear"],
                        horses=lead["men"] if lead["mounted"] else 0, guard=0, walls=0, work_farm=0, work_scav=0,
                        work_craft=0, work_build=0, ships=int(bool(lead["ship"])))
        else:
            seat = self.place(w["seat"])
            seat["ships"] = len(self.ships_at(seat["id"]))
        rank = self.one("SELECT count(*) c FROM warlord WHERE alive AND renown>%s", w["renown"])["c"] + 1
        of = self.one("SELECT count(*) c FROM warlord WHERE alive")["c"]
        num = {k["cell"]: k["h"] for k in self.q("SELECT cell, h FROM known WHERE warlord=%s", w["id"])}
        books = dict(seat, h=num.get(seat["id"], 0), renown=w["renown"], rank=min(rank, 255), of=min(of, 255), amb_kind=w["amb_kind"],
                     amb_n=w["amb_n"], amb_now=self.progress(w))
        out, marks, texts, size = [], [], [], 0

        def flush():
            w["serial"] += 1
            out.append(W.pack_report(w["serial"] & 0xFFFF, self.day, w["last_seq"], books, marks, texts))
            self.x("INSERT INTO payload VALUES (%s,%s,%s,%s)", w["id"], w["serial"], self.day, out[-1])
        for r in rows:
            ms = [dict(m, h=num.get(m.get("cell"), 0)) for m in r["marks"] if m["kind"] < 98]
            add = sum(len(W.pack_mark(m)) for m in ms) + len(W.squeeze(r["text"])) + 1
            if (texts or marks) and (size + add > R.MAX_SATCHEL or len(texts) >= 30 or len(marks) + len(ms) > 60):
                flush()
                marks, texts, size = [], [], 0
            marks += ms
            if r["text"]:
                texts.append(r["text"])
            size += add
        flush()
        self.x("UPDATE report SET mailed=true WHERE id = ANY(%s)", [r["id"] for r in rows])
        self.x("UPDATE warlord SET serial=%s WHERE id=%s", w["serial"], w["id"])
        return [cipher.wrap(w, t) for t in out]
