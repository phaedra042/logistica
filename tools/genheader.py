#!/usr/bin/env python3
# Copyright (C) 2026 phaedra042
# SPDX-License-Identifier: GPL-3.0-or-later
"""What the C64 and the server must agree on, written as client/gen.h."""
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "server"))
from logistica import wire as W, rules as R

h = f"/* Copyright (C) 2026 phaedra042\n * SPDX-License-Identifier: GPL-3.0-or-later\n * made by tools/genheader.py - do not edit */\n#define NPHRASE {len(W.PHRASES)}\n#define MAX_STEPS {R.MAX_STEPS}\n"
h += "static const char phrases[]=\n" + "".join(f'"{p}\\001"\n' for p in W.PHRASES) + ";\n"
h += "static const char *const makes[]={" + ",".join(f'"{m.capitalize()}"' for m in R.MAKES) + "};\n"
(ROOT / "client/gen.h").write_text(h)
