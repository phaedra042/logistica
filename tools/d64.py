#!/usr/bin/env python3
"""Just enough of a 1541 to read and write .d64 disk images.

  d64.py list DISK | get DISK NAME [FILE] | put DISK NAME FILE [prg|seq]
"""
import sys

SPT = [21] * 17 + [19] * 7 + [18] * 6 + [17] * 5
TYPES = {1: "seq", 2: "prg"}


class D64:
    def __init__(self, data=None, name="", did="LU"):
        if data:
            self.d = bytearray(data)
            if len(self.d) < 174848:
                raise ValueError("not a 35-track .d64 image")
            return
        self.d = bytearray(174848)
        b = self.sec(18, 0)
        b[0:4] = bytes([18, 1, 0x41, 0])
        for t in range(1, 36):
            n = SPT[t - 1]
            b[4 * t:4 * t + 4] = bytes([n]) + ((1 << n) - 1).to_bytes(3, "little")
        b[0x90:0xAB] = b"\xa0" * 27
        b[0x90:0x90 + len(name)] = name.encode()
        b[0xA2:0xA4] = did.encode()
        b[0xA5:0xA7] = b"2A"
        self.sec(18, 1)[1] = 0xFF
        self.take(18, 0)
        self.take(18, 1)

    def sec(self, t, s):
        o = (sum(SPT[:t - 1]) + s) * 256
        return memoryview(self.d)[o:o + 256]

    def is_free(self, t, s):
        return self.sec(18, 0)[4 * t + 1 + s // 8] >> (s % 8) & 1

    def take(self, t, s, free=False):
        b = self.sec(18, 0)
        if bool(self.is_free(t, s)) != free:
            b[4 * t + 1 + s // 8] ^= 1 << (s % 8)
            b[4 * t] += 1 if free else -1

    def free_blocks(self):
        return sum(self.sec(18, 0)[4 * t] for t in range(1, 36) if t != 18)

    def _entries(self):
        t, s = 18, 1
        while t:
            b = self.sec(t, s)
            for i in range(8):
                yield b[i * 32:i * 32 + 32], (t, s)
            t, s = b[0], b[1]

    def files(self):
        return {bytes(e[5:21]).rstrip(b"\xa0").decode("latin-1"): (TYPES.get(e[2] & 7, "?"), e[30] | e[31] << 8)
                for e, _ in self._entries() if e[2]}

    def _find(self, name):
        want = name.upper().encode().ljust(16, b"\xa0")
        return next((e for e, _ in self._entries() if e[2] and bytes(e[5:21]) == want), None)

    def _chain(self, t, s):
        seen = set()
        while t and (t, s) not in seen:
            seen.add((t, s))
            b = self.sec(t, s)
            yield t, s, bytes(b[2:] if b[0] else b[2:b[1] + 1])
            t, s = b[0], b[1]

    def read(self, name):
        e = self._find(name)
        return None if e is None else b"".join(x for *_, x in self._chain(e[3], e[4]))

    def delete(self, name):
        e = self._find(name)
        if e is not None:
            for t, s, _ in list(self._chain(e[3], e[4])):
                self.take(t, s, True)
            e[2] = 0

    def write(self, name, data, kind="seq"):
        self.delete(name)
        n = max(1, -(-len(data) // 254))
        if n > self.free_blocks():
            raise OSError(f"disk full: {name} needs {n} blocks, {self.free_blocks()} free")
        slot = next((e for e, _ in self._entries() if not e[2]), None)
        if slot is None:
            last = [p for _, p in self._entries()][-1]
            new = next(s for s in [(last[1] + 3 + i) % 19 for i in range(19)] if self.is_free(18, s))
            self.take(18, new)
            b = self.sec(18, new)
            b[:] = bytes(256)
            b[1] = 0xFF
            self.sec(*last)[0:2] = bytes([18, new])
            slot = b[0:32]
        spots, t, s = [], None, 0
        tracks = sorted((x for x in range(1, 36) if x != 18), key=lambda x: abs(x - 18))
        for t in tracks:                        # interleave 10, near the directory first
            for i in range(SPT[t - 1]):
                if len(spots) == n:
                    break
                for j in range(SPT[t - 1]):
                    q = (s + 10 + j) % SPT[t - 1]
                    if self.is_free(t, q):
                        self.take(t, q)
                        spots.append((t, q))
                        s = q
                        break
        for i, (t, q) in enumerate(spots):
            part = data[i * 254:i * 254 + 254]
            b = self.sec(t, q)
            b[:] = bytes(256)
            b[0:2] = bytes(spots[i + 1]) if i + 1 < n else bytes([0, len(part) + 1])
            b[2:2 + len(part)] = part
        slot[2:32] = bytes(30)
        slot[2] = 0x80 | {"seq": 1, "prg": 2}[kind]
        slot[3:5] = bytes(spots[0])
        slot[5:21] = name.upper().encode().ljust(16, b"\xa0")
        slot[30:32] = n.to_bytes(2, "little")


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
