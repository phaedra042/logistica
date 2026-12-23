# Copyright (C) 2026 phaedra042
# SPDX-License-Identifier: GPL-3.0-or-later
"""Finding the way: A* over the whole Earth."""
import heapq
import numpy as np
from . import grid as g, rules as R

_nb = None


def neighbour_table():
    """NCELLS x 8 array. Columns 0,1,3,6 are straight steps, the rest diagonal."""
    global _nb
    if _nb is None:
        cells = np.arange(g.NCELLS)
        first, cols = np.array(g.FIRST), np.array(g.COLS)
        band = np.array(g.BAND_OF_SHEET)[cells // 800]
        row = band * 20 + cells % 800 // 40
        col = (cells // 800 - first[band]) * 40 + cells % 40

        def at(r, c):
            b = r // 20
            c = c % cols[b]
            return (first[b] + c // 40) * 800 + r % 20 * 40 + c % 40
        out = [at(row, col - 1), at(row, col + 1)]
        for dr in (-1, 1):
            r2 = np.clip(row + dr, 0, g.ROWS - 1)
            c2 = ((2 * col + 1) * cols[r2 // 20] // (2 * cols[band]))
            c2 = np.where(cols[r2 // 20] == cols[band], col, c2)
            off = (r2 == row)                      # beyond a pole: stay put
            for dc in (-1, 0, 1):
                out.append(np.where(off, cells, at(r2, c2 + dc)))
        _nb = np.stack(out, 1).astype(np.int32)
    return _nb


DIAG = (False, False, True, False, True, True, False, True)


def landmasses(terrain):
    """Label connected land so 'you cannot walk there' is an instant answer."""
    nb = neighbour_table()
    label = np.zeros(g.NCELLS, np.int32)
    land = terrain != R.SEA
    k = 0
    for start in np.flatnonzero(land):
        if label[start]:
            continue
        k += 1
        label[start] = k
        front = np.array([start])
        while front.size:
            n = np.unique(nb[front])
            front = n[land[n] & (label[n] == 0)]
            label[front] = k
    return label


class Paths:
    def __init__(self, terrain, landmass):
        self.terr = terrain
        self.t = terrain.tolist()
        self.mass = landmass
        self.nb = neighbour_table()
        ll = np.radians(np.array([g.latlon(c) for c in range(g.NCELLS)]))
        radius = g.ROWS / np.pi                   # in cells
        la, lo = ll[:, 0], ll[:, 1]
        self.xyz = np.stack([np.cos(la) * np.cos(lo), np.cos(la) * np.sin(lo),
                             np.sin(la)], 1) * radius
        shore = (terrain == R.SEA) & (terrain[self.nb] != R.SEA).any(1)
        self.shore = shore.tolist()                        # water a raft will dare
        self.reach = landmasses(((terrain != R.SEA) | shore).astype(np.uint8))
        self.cache = {}

    def step_cost(self, a, b, boat=0):
        ta, tb = self.t[a], self.t[b]
        i = self.nb[a].tolist().index(b) if b in self.nb[a] else 0
        c = (R.COST[tb] if tb else R.SHIP_COST if boat == 2 else R.RAFT_COST) * (1.4 if DIAG[i] else 1)
        return c + (R.RAFT_BUILD if boat < 2 and tb == R.SEA and ta != R.SEA else 0)

    def find(self, a, b, boat=0, dock=None):
        """Cheapest path a..b inclusive, or None. boat 0: dry land only. 1: rafts,
        along the shore. 2: a ship, which can be boarded only at `dock`."""
        key = (a, b, boat, dock)
        if key not in self.cache:
            if len(self.cache) > 5000:
                self.cache.clear()
            self.cache[key] = self._find(a, b, boat, dock)
        return self.cache[key]

    def _find(self, a, b, boat, dock):
        if a == b:
            return [a]
        if self.t[b] == R.SEA or (not boat and self.mass[a] != self.mass[b]) or \
                (boat == 1 and self.reach[a] != self.reach[b]):
            return None
        d = self.xyz - self.xyz[b]
        # chord length never exceeds the walk, so this never overestimates on
        # land; at sea it is scaled to sailing speed when boats are allowed
        h = (np.sqrt((d * d).sum(1)) * (R.SHIP_COST if boat == 2 else 9.0)).tolist()
        t, nb, cost, shore = self.t, self.nb, list(R.COST), self.shore
        cost[0] = R.SHIP_COST if boat == 2 else R.RAFT_COST
        best, came, heap, done = {a: 0}, {}, [(h[a], a)], set()
        while heap:
            _, c = heapq.heappop(heap)
            if c == b:
                out = [c]
                while c != a:
                    c = came[c]
                    out.append(c)
                return out[::-1]
            if c in done:
                continue
            done.add(c)
            gc, wet = best[c], t[c] == 0
            for i, n in enumerate(nb[c].tolist()):
                tn = t[n]
                if tn == 0 and (not boat or (boat == 1 and not shore[n]) or (boat == 2 and not wet and c != dock)):
                    continue
                k = cost[tn] * (1.4 if DIAG[i] else 1)
                if tn == 11 and n != b:
                    k += 40                     # nobody crosses glass by choice
                if tn == 0 and not wet and boat == 1:
                    k += R.RAFT_BUILD
                k += gc
                if k < best.get(n, 1e18):
                    best[n], came[n] = k, c
                    heapq.heappush(heap, (k + h[n], n))
        return None

    def cost(self, path, boat=0):
        return sum(self.step_cost(a, b, boat) for a, b in zip(path, path[1:]))
