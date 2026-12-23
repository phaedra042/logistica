# Copyright (C) 2026 phaedra042
# SPDX-License-Identifier: GPL-3.0-or-later
# make            build the disk, build/logistica.d64  (needs cc65 and python3)
# make test       needs LOGISTICA_TEST_DB, an empty scratch database
CL65 ?= cl65
PY ?= python3
all: build/logistica.d64
client/gen.h: tools/genheader.py data/phrases.txt server/logistica/rules.py server/logistica/wire.py
	$(PY) tools/genheader.py
build/logistica.prg: client/main.c client/asm.s client/gen.h client/ascii.h
	mkdir -p build
	$(CL65) -t c64 -Oirs -Cl -o $@ -m build/logistica.map -Ln build/logistica.lbl client/main.c client/asm.s
build/logistica.d64: build/logistica.prg tools/mkdisk.py server/logistica/d64.py
	$(PY) tools/mkdisk.py $< $@
test:
	$(PY) -m pytest -q tests
clean:
	rm -rf build client/gen.h client/*.o
.PHONY: all test clean
