#!/usr/bin/env python3
"""mkdisk.py PRG D64 - a fresh game disk. CAMPAIGN, INBOX and OUTBOX appear in play."""
import sys
from d64 import D64
d = D64(name="LOGISTICA ULTIMA")
d.write("LOGISTICA", open(sys.argv[1], "rb").read(), "prg")
open(sys.argv[2], "wb").write(d.d)
print(sys.argv[2], d.free_blocks(), "blocks free")
