# Copyright (C) 2026 phaedra042
# SPDX-License-Identifier: GPL-3.0-or-later
"""Every number you might want to tune lives here."""

SEA, STEPPE, FARM, FOREST, JUNGLE, HILL, MOUNT, DESERT, TUNDRA, ICE, MARSH, GLASS = range(12)

#            name        cost farm wild forage hazard
# cost  : tenths of a day for a walker to enter the cell
# farm  : rations grown per farm hand per day, year-round average
# wild  : what hunting and gathering adds to a town
# forage: chance a hungry traveller finds food in a day
# hazard: chance a day that a lone traveller simply never arrives
TERRAIN = [
    ("SEA",       4, 0.0, 0.0, .30, .004),
    ("STEPPE",   10, 2.7, 0.5, .40, .004),
    ("FARMLAND", 10, 3.2, 0.7, .65, .005),
    ("FOREST",   14, 2.4, 0.9, .60, .006),
    ("JUNGLE",   20, 2.5, 1.0, .60, .012),
    ("HILLS",    15, 2.3, 0.7, .45, .006),
    ("MOUNTAIN", 25, 1.7, 0.6, .25, .012),
    ("DESERT",   13, 1.5, 0.5, .08, .010),
    ("TUNDRA",   14, 1.4, 0.9, .25, .010),
    ("ICE",      25, 0.5, 0.6, .04, .020),
    ("MARSH",    20, 2.3, 1.0, .55, .012),
    ("GLASS",    12, 0.0, 0.0, .02, .120),
]
COST = [t[1] for t in TERRAIN]
FORAGE = [t[4] for t in TERRAIN]
HAZARD = [t[5] for t in TERRAIN]

YEAR = 360                      # days
FIRST_DAY = 75                  # early spring in the north
MAX_SATCHEL = 1500              # bytes of plain text in one mailed satchel
QUIET_AFTER = 90                # stop writing to a warlord silent this long

BACK_LOAD = 2                   # THE rule: a march is a day's walk with two days' rations on your back
BACK_MAX = 10                   # you can carry more, but
BACK_DRAG = .05                 # each day's food past two costs this much of your pace, until it is eaten
HORSE_FREE = 6                  # a rider's horse takes this many before it slows
CART_LOAD = 40                  # rations on a handcart
CART_SCRAP = 4

# What the old world left. Guns per head are the real figures for each country
# (data/guns.csv) times this. Nobody can make another.
OLD_WORLD_LEFT = 0.20
MAKES = ["", "AMERICAN", "LATIN", "EUROPEAN", "AFRICAN", "ASIAN", "PACIFIC"]   # rounds fit only their own make
ROUNDS_PER_GUN = 60             # what lies beside each surviving gun, on average
ROUNDS_A_FIGHT = 20             # what a gun eats in one battle
GUN_POWER = 3.5                 # against 1.3 for a man with a spear and .5 with bare hands
POUCH = 40                      # rounds a gunman carries for nothing
GUN_WEIGHT, ROUNDS_PER_RATION = 4, 50      # beyond that: a cart holds 10 guns or 2,000 rounds

GUN_FIND = .05                  # guns a digger turns up a day on glass, where everyone once had one

SHIPS = 40                      # in the whole world, and nobody can build one
SHIP_MEN, SHIP_CARTS = 150, 60
SHIP_LOAD = 60                  # days of food per head, from your own port
SHIP_COST = 2                   # tenths of a day a cell: five times walking pace
RAFT_LOAD = 5                   # rafts are free, slow, and never leave sight of land
RAFT_COST = 12
RAFT_BUILD = 30                 # tenths of a day to knock one together
MAX_HOPS = 4                    # towns a messenger will try before he gives up looking for you
SPEED_FOOT, SPEED_CART, SPEED_HORSE = 10, 7, 20
FORAGE_CAP = 60                 # rations a day one cell can yield to a band

HEARSAY = 8                     # marches: how far people will walk to a place they only know by name

GRUMBLE_AT, BREAK_AT = 30, 60   # days without word from the warlord

# the verbs of an order slip; each step is (verb, a, n)
GO, HEAD, WAIT, DROP, TALK, STORM, RAID, HOLD, DIG, SETTLE, RETURN, BOARD, ARM, OFFER, FOR = range(1, 16)
TRADE = 16                      # stewards write this one; players cannot
VERBS = ["", "GO", "HEAD", "WAIT", "DROP", "TALK", "STORM", "RAID", "HOLD", "DIG", "SETTLE", "RETURN", "BOARD", "ARM", "OFFER", "FOR", "TRADE"]
MAX_STEPS = 12
SETTLE_MIN = 40
LETTER = 160                    # letters are short: paper is Old World too

FOOD, SCRAP, ARMS, GUNS, ROUNDS = range(1, 6)
GOODS = ["", "rations", "scrap", "arms", "guns", "rounds"]
GOODS_WEIGHT = [0, 1, 1, 1, 4, 1 / 50]     # in rations; the last two match GUN_WEIGHT and ROUNDS_PER_RATION
KEEP_DAYS = 15                  # a steward never trades away his last fortnight of food
GIVE_UP = 3                     # caravans lost in a row before a steward stops sending them

BREAD, CROWN, ROAD, THRONE = range(1, 5)
AMBITIONS = {BREAD: "BREAD", CROWN: "CROWN", ROAD: "THE LONG ROAD", THRONE: "THRONE"}

PLAYTEST_APART = (3, 6)          # marches between neighbouring warlords while the playtest setting is on

START = dict(pop=420, food=9000, scrap=140, arms=60, horses=8, walls=1)
