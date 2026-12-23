# Copyright (C) 2026 phaedra042
# SPDX-License-Identifier: GPL-3.0-or-later
"""The codebook: Speck64/128 in SIV mode, wrapped in typeable letter groups.

Speck because its round is byte rotates, adds and xors, which is about all a
6502 is good at. SIV because a C64 has no trustworthy source of random
numbers: the tag doubles as the nonce, so there is nothing to get wrong. A
message that decrypts with a good tag was written by someone holding the
codebook, which is what the server trusts. The From: line is not.
"""
import hmac
import re

M = 0xFFFFFFFF
ALPHA = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"             # no I L O U
VAL = {c: i for i, c in enumerate(ALPHA)} | {"O": 0, "I": 1, "L": 1}
ORDERS, REPORT = 1, 2
BEGIN, END = "+++ LOGISTICA ULTIMA", "+++ ENDS"


class Garbled(ValueError):
    pass


def schedule(key):
    k, *l = [int.from_bytes(key[i:i + 4], "little") for i in range(0, 16, 4)]
    out = []
    for i in range(27):
        out.append(k)
        n = ((l[i % 3] >> 8 | l[i % 3] << 24) + k & M) ^ i
        l[i % 3] = n
        k = ((k << 3 | k >> 29) & M) ^ n
    return out


def block(rk, b):
    y, x = int.from_bytes(b[:4], "little"), int.from_bytes(b[4:], "little")
    for k in rk:
        x = ((x >> 8 | x << 24) + y & M) ^ k
        y = ((y << 3 | y >> 29) & M) ^ x
    return y.to_bytes(4, "little") + x.to_bytes(4, "little")


def _keys(master):
    m = schedule(master)
    d = [block(m, bytes([i]) + bytes(7)) for i in range(4)]
    return schedule(d[0] + d[1]), schedule(d[2] + d[3])


def _xor(a, b):
    return bytes(p ^ q for p, q in zip(a, b))


def _tag(rk, kind, wid, text):
    t = block(rk, bytes([kind]) + wid.to_bytes(2, "little") + len(text).to_bytes(2, "little") + bytes(3))
    for i in range(0, len(text), 8):
        t = block(rk, _xor(t, text[i:i + 8].ljust(8, b"\0")))
    return t


def _ctr(rk, tag, data):
    out = bytearray()
    for i in range(0, len(data), 8):
        n = (int.from_bytes(tag[:2], "little") ^ (i // 8)).to_bytes(2, "little") + tag[2:]
        out += _xor(data[i:i + 8], block(rk, n))
    return bytes(out)


def seal(master, kind, wid, text):
    mac, enc = _keys(master)
    tag = _tag(mac, kind, wid, text)
    return bytes([kind]) + wid.to_bytes(2, "little") + tag + _ctr(enc, tag, text)


def peek(env):
    if len(env) < 12:
        raise Garbled("too short")
    return env[0], int.from_bytes(env[1:3], "little")


def unseal(master, env):
    kind, wid = peek(env)
    mac, enc = _keys(master)
    text = _ctr(enc, env[3:11], env[11:])
    if not hmac.compare_digest(_tag(mac, kind, wid, text), env[3:11]):
        raise Garbled("wrong codebook, or the message was damaged")
    return text


# --- letter groups -------------------------------------------------------

def _b32(data):
    n = -(-len(data) * 8 // 5)
    v = int.from_bytes(data, "big") << (n * 5 - len(data) * 8)
    return "".join(ALPHA[v >> 5 * i & 31] for i in range(n - 1, -1, -1))


def _unb32(s):
    v = 0
    for c in s:
        v = v << 5 | VAL[c]
    n = len(s) * 5 // 8
    return (v >> (len(s) * 5 - n * 8)).to_bytes(n, "big")


def check(line_no, chars):
    """Two check letters. Catches any slip or swap, and lines out of order."""
    a, b = line_no % 31, 0
    for c in chars:
        a = (a + VAL[c]) % 31
        b = (b + a) % 31
    return ALPHA[a] + ALPHA[b]


def armour(env, eol="\n"):
    s = _b32(env)
    out = [BEGIN]
    for i in range(0, len(s), 30):
        ln = s[i:i + 30]
        out.append(" ".join(ln[j:j + 5] for j in range(0, len(ln), 5)) + " " + check(i // 30 + 1, ln))
    return eol.join(out + [END]) + eol


def dearmour(text):
    """Find every coded message in an email, however it has been quoted."""
    found, cur = [], None
    for raw in re.split(r"[\r\n]+", text.upper()):
        ln = raw.strip("> \t")
        if ln.startswith("+++"):
            if "LOGISTICA" in ln:
                cur = []
            elif cur is not None:
                found.append(_unb32("".join(cur)))
                cur = None
        elif cur is not None and ln:
            s = re.sub(r"[\s-]", "", ln)
            if any(c not in VAL for c in s) or len(s) < 3 or \
                    check(len(cur) + 1, s[:-2]) != "".join(ALPHA[VAL[c]] for c in s[-2:]):
                raise Garbled(f"line {len(cur) + 1} does not check: {ln[:40]}")
            cur.append(s[:-2])
    if cur is not None:
        raise Garbled("the message has no +++ ENDS line")
    return found


def codebook(wid, key):
    """What the warlord types into the machine, once: 7 groups of 4.
    The key's first two bytes are the warlord number, so 14 are secret."""
    s = _b32(wid.to_bytes(2, "little") + key[2:])
    s += check(0, s)
    return "-".join(s[i:i + 4] for i in range(0, 28, 4))


def wrap(warlord, plain):
    """One satchel, sealed to its warlord and ready for the post."""
    return armour(seal(bytes(warlord["key"]), REPORT, warlord["id"], bytes(plain)))
