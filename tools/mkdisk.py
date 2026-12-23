#!/usr/bin/env python3
# Copyright (C) 2026 phaedra042
# SPDX-License-Identifier: GPL-3.0-or-later
"""mkdisk.py PRG D64 - the game on a disk. The server copies it onto
each new player's first disk."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from logistica.d64 import D64
d = D64(name="LOGISTICA ULTIMA")
d.write("LOGISTICA", open(sys.argv[1], "rb").read(), "prg")
open(sys.argv[2], "wb").write(d.d)
print(sys.argv[2], d.free_blocks(), "blocks free")
