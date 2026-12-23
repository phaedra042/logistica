#!/usr/bin/env python3
# Copyright (C) 2026 phaedra042
# SPDX-License-Identifier: GPL-3.0-or-later
"""Draw the world from public map data. Only needed to REBUILD the map:
the results are committed in data/.

  Coast, climate : Koeppen-Geiger raster (Rubel et al. 2017) via kgcpy, BSD
  Relief         : ETOPO 20-minute grid (NOAA, public domain) via basemap 1.0.7
  Towns, wetlands: Natural Earth 10m (public domain)

usage: mapmaker.py GEO_DIR
"""
import csv, gzip, json, os, re, sys
from pathlib import Path
import numpy as np
from PIL import Image
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "server"))
from logistica import grid as g
from logistica.path import landmasses
Image.MAX_IMAGE_PIXELS = None
geo = Path(sys.argv[1])
SEA, STEPPE, FARM, FOREST, JUNGLE, HILL, MOUNT, DESERT, TUNDRA, ICE, MARSH, GLASS = range(12)

import kgcpy
kg = np.array(Image.open(Path(kgcpy.__file__).parent / "kmz_int_reshape.png"))
H, W = kg.shape
sea = kg == 32
def topo_at(lat, lon):
    r = np.clip(((90 - lat) * 3).astype(int), 0, 539)
    c = np.round(((lon - 20.1666667) % 360) * 3).astype(int) % 1080
    return r, c
raw = np.array(gzip.open(geo / "e_v1.0.7rel.gz").read().split(), float).reshape(540, 1081)[::-1, :1080]
assert raw[int((90 - 28) * 3), int(((87 - 20.17) % 360) * 3)] > 3000, "relief grid misaligned"
hi = lo = np.maximum(raw, 0)
for dr in (-1, 0, 1):
    for dc in (-1, 0, 1):
        s = np.roll(np.roll(np.maximum(raw, 0), dr, 0), dc, 1)
        hi, lo = np.maximum(hi, s), np.minimum(lo, s)
relief = hi - lo

ll = np.array([g.latlon(c) for c in range(g.NCELLS)])
lat, lon = ll[:, 0], ll[:, 1]
# sample climate on a 5x5 mesh inside each cell; take land share and commonest climate
votes = np.zeros((g.NCELLS, 33), np.uint8)
dlon = np.array([360 / g.COLS[g.BAND_OF_SHEET[c // 800]] for c in range(0, g.NCELLS, 800)]).repeat(800)
for i in range(5):
    for j in range(5):
        la, lo_ = lat + (i - 2) / 5 * 180 / g.ROWS, lon + (j - 2) / 5 * dlon
        z = kg[np.clip(((90 - la) * H / 180).astype(int), 0, H - 1), ((lo_ + 180) * W / 360).astype(int) % W]
        votes[np.arange(g.NCELLS), z] += 1
land = 25 - votes[:, 32]
clim = votes[:, 1:32].argmax(1) + 1

towns = []
for f in json.load(open(geo / "ne_10m_populated_places_simple.geojson"))["features"]:
    p = f["properties"]
    name = re.sub(r"[^A-Z0-9 .'-]", "", (p["nameascii"] or p["name"]).upper()).strip()
    while len(name) > 14:
        name = name.rsplit(" ", 1)[0] if " " in name else name[:14]
    if name:
        towns.append((max(p["pop_max"], 0), name, p["latitude"], p["longitude"], p["adm0name"]))
towns.sort(key=lambda t: (-t[0], t[1]))

terr = np.full(g.NCELLS, SEA, np.uint8)
isl = land >= 13
for pop, n, la, lo_, _ in towns:            # a town always stands on land
    isl[g.from_latlon(la, lo_)] = True
settled = np.zeros(g.NCELLS, bool)
for pop, n, la, lo_, _ in towns:
    if pop < 40000: continue
    ring = {g.from_latlon(la, lo_)}
    for _ in range(3 if pop > 300000 else 2):
        ring |= {k for c in ring for k, _d in g.neighbours(c)}
    settled[list(ring)] = True
r, c = topo_at(lat, lon)
rel, elev = relief[r, c], raw[r, c]
base = np.full(g.NCELLS, FARM, np.uint8)
base[np.isin(clim, [1, 2])] = JUNGLE
base[np.isin(clim, [3, 4, 5, 6])] = STEPPE
base[np.isin(clim, [7, 8])] = DESERT
temperate = ((clim >= 9) & (clim <= 29)) & ~np.isin(clim, [11, 14, 17, 20, 21, 24, 25, 28, 29])
base[(clim >= 9) & (clim <= 29) & ~(temperate & settled)] = FOREST
base[np.isin(clim, [1, 2, 3, 4]) & settled & (votes[:, 1:5].sum(1) > 0)] = FARM
base[clim == 31] = TUNDRA
base[(rel > 650) & (base != ICE)] = HILL
base[(rel > 1500) | (elev > 3800)] = MOUNT
base[clim == 30] = ICE
from shapely.geometry import shape
from shapely import contains_xy
for f in json.load(open(geo / "ne_10m_geography_regions_polys.geojson"))["features"]:
    k = f["properties"]["FEATURECLA"]
    if k in ("Wetlands", "Delta"):
        base[contains_xy(shape(f["geometry"]), lon, lat) & (base != DESERT)] = MARSH
for a, b, x, y in [(56, 65, 66, 84), (-21, -16, -59, -55.5), (6, 10, 29, 32), (51.5, 53, 25, 30)]:
    base[(lat > a) & (lat < b) & (lon > x) & (lon < y) & (np.random.default_rng(7).random(g.NCELLS) < .6) & (rel < 300)] = MARSH
for f in json.load(open(geo / "ne_10m_lakes.geojson"))["features"]:
    if f["properties"]["scalerank"] <= 1 and f["geometry"]:
        isl[contains_xy(shape(f["geometry"]), lon, lat)] = False    # great lakes are sailed, not walked
terr[isl] = base[isl]

glass, living, used = [], [], set()
for pop, n, la, lo_, _ in towns:
    c = g.from_latlon(la, lo_)
    if terr[c] == SEA: terr[c] = base[c]        # lakeside towns keep their feet dry
for pop, n, la, lo_, ctry in towns:
    c = g.from_latlon(la, lo_)
    if c in used or lat[c] < -60: continue
    used.add(c)
    if pop >= 2_000_000:
        glass.append((c, n, pop, ctry)); terr[c] = GLASS
    else:
        living.append((c, n, pop, ctry))
# no two towns within a day of each other, biggest first
keep = []
occupied = set(c for c, *_ in glass)
LIMIT = int(os.environ.get("TOWNS", 3400))
for t in living:
    near = {t[0]} | {k for k, _ in g.neighbours(t[0])}
    if near & occupied: continue
    keep.append(t); occupied.add(t[0])
keep = keep[:LIMIT]
print("towns kept", len(keep), "of", len(living), "glass", len(glass))

(ROOT / "data").mkdir(exist_ok=True)
np.savez_compressed(ROOT / "data/world.npz", terrain=terr, landmass=landmasses(terr))
with open(ROOT / "data/places.csv", "w", newline="") as f:
    w = csv.writer(f); w.writerow(["cell", "name", "kind", "oldpop", "country"])
    for c, n, pop, k in sorted(keep): w.writerow([c, n, "town", pop, k])
    for c, n, pop, k in sorted(glass): w.writerow([c, n, "glass", pop, k])
names = ["sea","steppe","farmland","forest","jungle","hills","mountain","desert","tundra","ice","marsh","glass"]
cnt = np.bincount(terr, minlength=12)
print({n: int(k) for n, k in zip(names, cnt)}, "land", int(cnt[1:].sum()))

# ---- a picture for the umpire. Players never get one.
pal = np.array([[30,50,110],[190,180,90],[120,190,70],[40,110,50],[20,80,40],[150,120,80],[110,90,80],[230,200,130],[150,170,160],[240,245,255],[70,120,110],[255,60,200]], np.uint8)
out = np.zeros((660, 1320, 3), np.uint8)
for r in range(660):
    n = g.COLS[r // 20]
    out[r] = pal[terr[[g.cell_at(r, int(x * n / 1320)) for x in range(1320)]]]
Image.fromarray(out).save(ROOT / "docs/umpire-map.png")
