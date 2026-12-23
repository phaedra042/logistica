#!/usr/bin/env python3
# Copyright (C) 2026 phaedra042
# SPDX-License-Identifier: GPL-3.0-or-later
"""Look inside a .d64 disk image, or change one.

  d64.py list DISK | get DISK NAME [FILE] | put DISK NAME FILE [prg|seq]
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from logistica.d64 import D64

if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    cmd, path, *a = sys.argv[1:]
    d = D64(open(path, "rb").read())
    if cmd == "list":
        for n, (k, b) in d.files().items():
            print(f"{b:4} {n:16} {k}")
        print(d.free_blocks(), "blocks free")
    elif cmd == "get":
        x = d.read(a[0])
        if x is None:
            sys.exit("no such file")
        open(a[1], "wb").write(x) if len(a) > 1 else sys.stdout.buffer.write(x.replace(b"\r", b"\n"))
    elif cmd == "put":
        d.write(a[0], open(a[1], "rb").read(), a[2] if len(a) > 2 else "seq")
        open(path, "wb").write(d.d)
