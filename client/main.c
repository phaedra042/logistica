/* Copyright (C) 2026 phaedra042
 * SPDX-License-Identifier: GPL-3.0-or-later */
/* LOGISTICA ULTIMA - the warlord's table, for the Commodore 64.
 *
 * Writes orders, reads reports, knows nothing. There is no map in here and
 * no position is ever sent to it: a place is a name and a private number.
 * Paper and a pencil are part of the game.
 */
#include "ascii.h"
#include <cbm.h>
#include <peekpoke.h>
#include <string.h>
#include <stdlib.h>
#include "gen.h"

typedef unsigned char u8;
typedef unsigned int u16;
typedef unsigned long u32;

void __fastcall__ speck(const u8 *rk);
extern u8 sx[4], sy[4], gl[8];
#pragma zpsym("sx")
#pragma zpsym("sy")
void font_on(void);
void __fastcall__ rom_glyph(u8 code);

#define SCR ((u8 *)0x0400)
#define COL ((u8 *)0xD800)
enum { BLACK, WHITE, RED, CYAN, PURPLE, GREEN, BLUE, YELLOW, ORANGE, BROWN, PINK, DGREY, GREY, LGREEN, LBLUE, LGREY };
#define INK LGREY
#define HOT YELLOW
#define DIM DGREY

/* keys, as GETIN gives them */
#define K_RET 13
#define K_DEL 20
#define K_DOWN 17
#define K_UP 145
#define K_BACK 95          /* left arrow */

enum { OP_SEND = 1, OP_WORK, OP_RECALL, OP_AMBITION, OP_SPREAD, OP_DEAL };
enum { GO = 1, HEAD, WAIT, DROP, TALK, STORM, RAID, HOLD, DIG, SETTLE, RETURN, BOARD, ARM, OFFER, FOR };
#define LETTER 160
#define F_HORSE 1
#define F_BOAT 2
#define F_RIDER 4
#define F_SHIP 8
#define F_LEAD 16
#define NMAKE 6
enum { M_GONE, M_OWN, M_FREE, M_RIVAL, M_DEPOT, M_BAND, M_COURIER, M_RUIN };

/* ---- what is saved to disk: file CAMPAIGN ---------------------------- */
typedef struct { u8 kind, num; u16 h, day, a, b; char name[15]; } Mark;
#define MAXMARK 160
#define JSIZE 6000
#define QSIZE 900
static struct {
    char magic[4];
    u8 key[16];                 /* offset 4; first two bytes are the warlord number */
    u16 serial;                 /* offset 20 */
    u16 seq;                    /* offset 22 */
    u16 day, ack, seat, pop, food10, scrap, arms, horses, guard;
    u8 walls, work[4], ships; u16 guns[NMAKE + 1], rounds[NMAKE + 1];
    u16 renown; u8 rank, of, amb; u16 amb_n, amb_now;
    u8 nmark, nq; u16 qlen, jlen, unread;
    Mark mark[MAXMARK];
    u8 q[QSIZE];                /* sealed when full or when told: [len][order]... */
    u8 j[JSIZE];                /* reports: [day lo][day hi][squeezed text][0]... */
} C;

static u8 dev = 8;
static u8 env[2200];
static u16 envlen;
static u8 rkmac[108], rkenc[108];
static char line[42];
static u16 phr[128];
static u8 row, ink = INK;
static u8 printing;

static const char alpha[] = "0123456789ABCDEFGHJKMNPQRSTVWXYZ";
static const char *const dirs[] = { "north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west" };
static const char *const verbs[] = { "", "go to ", "head ", "wait", "drop ", "talk", "storm", "raid", "hold", "dig", "settle", "return", "board the ship", "hand over the guns", "offer ", "for " };
static const char *const goods[] = { "", "food", "scrap", "arms", "guns", "rounds" };

/* ---- screen ----------------------------------------------------------- */
static u8 __fastcall__ code(u8 c)
{
    if (c >= 0x61 && c < 0x7B) return c - 0x60;
    if (c == 0x40) return 0;
    if (c >= 0x5B && c < 0x60) return c - 0x40;
    return c;
}
static void at(u8 x, u8 y, const char *s, u8 col)
{
    static u8 *p; static u8 *k; static u8 c;
    p = SCR + y * 40 + x; k = COL + y * 40 + x;
    while ((c = *s++) != 0) { *p++ = code(c); *k++ = col; }
}
static void num(u8 x, u8 y, u16 n, u8 col)
{
    static char b[7];
    utoa(n, b, 10); at(x, y, b, col);
}
static void wipe(u8 from, u8 to)
{
    memset(SCR + from * 40, 32, (to - from) * 40);
    memset(COL + from * 40, INK, (to - from) * 40);
}
static void bar(const char *title)
{
    static u8 i;
    wipe(0, 25);
    at(1, 0, title, WHITE);
    if (C.day) { at(33, 0, "day", WHITE); num(37, 0, C.day, WHITE); }
    for (i = 0; i < 40; ++i) { SCR[i] |= 0x80; COL[i] = GREEN; }
}
static void foot(const char *s) { wipe(24, 25); at(1, 24, s, LGREEN); }

static void beep(u8 hi, u8 n)
{
    static u16 w;
    POKE(0xD418, 12); POKE(0xD405, 9); POKE(0xD406, 0);
    POKE(0xD401, hi); POKE(0xD404, 0x11);
    for (w = 0; w < (u16)n << 7; ++w) {}
    POKE(0xD404, 0x10);
}
static u8 key(void)
{
    static u8 k;
    while ((k = cbm_k_getin()) == 0) {}
    if (k >= 0xC1 && k <= 0xDA) k &= 0x7F;
    return k;
}
static void say(const char *s) { foot(s); }
static void moan(const char *s) { foot(s); memset(COL + 24 * 40, PINK, 40); beep(8, 40); }
static u8 sure(const char *s) { foot(s); return key() == 'Y'; }

/* line input at row y; returns 0 if abandoned */
static u8 ask(u8 x, u8 y, u8 max)
{
    static u8 n, k, *p;
    n = 0; p = SCR + y * 40 + x;
    memset(p, 32, max + 1); memset(COL + y * 40 + x, WHITE, max + 1);
    for (;;) {
        p[n] = 160;
        k = key();
        p[n] = 32;
        if (k == K_RET) { line[n] = 0; return 1; }
        if (k == K_BACK) { line[0] = 0; return 0; }
        if (k == K_DEL) { if (n) p[--n] = 32; }
        else if (k >= 32 && k < 0x5E && n < max) { line[n] = k; p[n++] = code(k); }
    }
}

/* ---- running text: word wrap to the screen or the printer ------------- */
static char word[40];
static u8 wl, tx, top, bottom, spill;
static void newline(void)
{
    if (printing) cbm_k_bsout(13);
    tx = 0; ++row;
}
static void flushword(void)
{
    static u8 i, c;
    if (!wl) return;
    if (tx + wl > 38) newline();
    word[wl] = 0;
    if (printing) {
        for (i = 0; i < wl; ++i) {
            c = word[i];                                    /* ASCII to printer PETSCII */
            if (c >= 0x61 && c < 0x7B) c -= 0x20; else if (c >= 0x41 && c < 0x5B) c += 0x80;
            cbm_k_bsout(c);
        }
        if (tx + wl < 38) cbm_k_bsout(' ');
    } else if (row >= top && row < bottom) at(tx + 1, row, word, ink);
    else if (row >= bottom) spill = 1;
    tx += wl + 1; wl = 0;
}
static void __fastcall__ out(u8 c)
{
    if (c == ' ') flushword();
    else if (c == 10) { flushword(); newline(); }
    else { word[wl++] = c; if (wl == 38) flushword(); }
}
static void outs(const char *s) { while (*s) out(*s++); }
static void outn(u16 n) { static char b[7]; utoa(n, b, 10); outs(b); }
static const u8 *unsqueeze(const u8 *p)
{
    static const char *s; static u8 c;
    while ((c = *p++) != 0) {
        if (c & 0x80) { s = phrases + phr[c & 0x7F]; while (*s != 1) out(*s++); }
        else out(c);
    }
    flushword();
    return p;
}

/* ---- the codebook: Speck64/128 in SIV mode, twin of server/cipher.py -- */
static void schedule(const u8 *k, u8 *rk)
{
    static u32 l[3], a, n; static u8 i, m;
    memcpy(&a, k, 4); memcpy(l, k + 4, 12);
    for (i = 0; i < 27; ++i) {
        memcpy(rk, &a, 4); rk += 4;
        m = i % 3;
        n = l[m];
        n = ((n >> 8) | (n << 24)) + a; n ^= i;
        l[m] = n;
        a = ((a << 3) | (a >> 29)) ^ n;
    }
}
static void makekeys(void)
{
    static u8 d[32], i;
    schedule(C.key, rkmac);
    for (i = 0; i < 4; ++i) {
        memset(sy, 0, 4); memset(sx, 0, 4); sy[0] = i;
        speck(rkmac);
        memcpy(d + i * 8, sy, 4); memcpy(d + i * 8 + 4, sx, 4);
    }
    schedule(d, rkmac); schedule(d + 16, rkenc);
}
static void mix(const u8 *p, u16 left)
{
    static u8 i;
    for (i = 0; i < 4; ++i) { if (i < left) sy[i] ^= p[i]; if (i + 4 < left) sx[i] ^= p[i + 4]; }
}
/* env: kind, warlord(2), tag(8), text. Leaves the tag in t. */
static u8 t[8];
static void mactag(void)
{
    static u16 i, n;
    n = envlen - 11;
    memset(sy, 0, 4); memset(sx, 0, 4);
    sy[0] = env[0]; sy[1] = env[1]; sy[2] = env[2]; sy[3] = n; sx[0] = n >> 8;
    speck(rkmac);
    for (i = 0; i < n; i += 8) { mix(env + 11 + i, n - i); speck(rkmac); }
    memcpy(t, sy, 4); memcpy(t + 4, sx, 4);
}
static void ctr(void)
{
    static u16 i, n; static u8 j, *p;
    p = env + 11; n = envlen - 11;
    for (i = 0; n; ++i) {
        memcpy(sy, env + 3, 4); memcpy(sx, env + 7, 4);
        sy[0] ^= i; sy[1] ^= i >> 8;
        speck(rkenc);
        for (j = 0; j < 8 && n; ++j, --n) *p++ ^= j < 4 ? sy[j] : sx[j - 4];
    }
}

/* ---- letter groups ----------------------------------------------------- */
static u8 ca, cb;
static void check(u8 v)
{
    ca += v; while (ca >= 31) ca -= 31;
    cb += ca; if (cb >= 31) cb -= 31;
}
static u8 val(u8 c)
{
    static u8 i;
    if (c == 'O') return 0;
    if (c == 'I' || c == 'L') return 1;
    for (i = 0; i < 32; ++i) if (alpha[i] == c) return i;
    return 255;
}
static u8 lineno, inmsg, ll; static char lb[82];
static u16 bits; static u8 nbits;
static void startmsg(void) { envlen = 0; bits = 0; nbits = 0; lineno = 0; inmsg = 1; }
/* one line of code in lb[0..ll-1]; 0 if it does not check */
static u8 codeline(void)
{
    static u8 i, n, v; static u8 w[82];
    n = 0;
    for (i = 0; i < ll; ++i) {
        v = lb[i];
        if (v == ' ' || v == '-') continue;
        if ((v = val(v)) == 255) return 0;
        w[n++] = v;
    }
    if (n < 3) return 0;
    n -= 2;
    ca = (lineno + 1) % 31; cb = 0;
    for (i = 0; i < n; ++i) check(w[i]);
    if (ca != w[n] || cb != w[n + 1]) return 0;
    ++lineno;
    for (i = 0; i < n; ++i) {
        bits = (bits << 5) | w[i]; nbits += 5;
        if (nbits >= 8) { nbits -= 8; if (envlen < sizeof env) env[envlen++] = bits >> nbits; bits &= (1 << nbits) - 1; }
    }
    return 1;
}

/* ---- disk --------------------------------------------------------------- */
static char dosmsg[41];
/* Channel 15 stays open for good: closing it makes a 1541 close every other
 * file as well. Sends a command and returns the drive's error number. */
static u8 dos(const char *cmd)
{
    static int n;
    POKE(0x90, 0);              /* the Kernal leaves the last end-of-file standing in ST */
    if (*cmd) cbm_write(15, cmd, strlen(cmd));
    n = cbm_read(15, dosmsg, 40);
    POKE(0x90, 0);              /* and it would stop the next read or write dead */
    if (n < 2) { strcpy(dosmsg, "No answer from the drive."); return 255; }
    dosmsg[n] = 0;
    if (dosmsg[n - 1] == 13) dosmsg[n - 1] = 0;
    return (dosmsg[0] - '0') * 10 + dosmsg[1] - '0';
}
static u8 create(const char *name)          /* open name for writing on 2 */
{
    static char b[24];
    strcpy(b, "S0:"); strcat(b, name); dos(b);
    strcpy(b, "0:"); strcat(b, name); strcat(b, ",S,W");
    cbm_open(2, dev, 2, b);
    return dos("");
}
static u8 opened(const char *name)
{
    static char b[24];
    strcpy(b, "0:"); strcat(b, name); strcat(b, ",S,R");
    cbm_open(2, dev, 2, b);
    if (dos("")) { cbm_close(2); return 0; }
    return 1;
}
/* Report disks come and go; the campaign lives on the player's own. Do not
 * write until that one is in the drive. */
static u8 settled;                          /* is there a CAMPAIGN somewhere yet? */
static u8 mine(void)
{
    static u8 b[22]; static int n;
    for (;;) {
        dos("I0");                          /* look again: it may be a different disk */
        if (!settled) return 1;
        if (opened("CAMPAIGN") || opened("CAMPAIGN.NEW")) {
            n = cbm_read(2, b, 22); cbm_close(2);
            if (n == 22 && b[4] == C.key[0] && b[5] == C.key[1]) return 1;
        }
        moan("Put your OWN disk in. RETURN, or N new");
        if (key() == 'N') return 1;         /* carry on from this disk instead */
    }
}
static u8 save(void)
{
    static u8 e;
    mine();
    say("Writing CAMPAIGN...");
    /* write the new one first, so a pulled plug never costs you the war */
    e = create("CAMPAIGN.NEW");
    if (!e) {
        /* the journal is last and only as long as it needs to be */
        u16 n = sizeof C - JSIZE + C.jlen;
        if (cbm_write(2, &C, n) != (int)n) e = 254;
    }
    cbm_close(2);
    if (!e) e = dos("");
    if (e) { moan(dosmsg); key(); return 0; }
    dos("S0:CAMPAIGN");
    dos("R0:CAMPAIGN=CAMPAIGN.NEW");
    settled = 1;
    return 1;
}
static u8 load(void)
{
    static int n; static u8 *p;
    if (!opened("CAMPAIGN") && !opened("CAMPAIGN.NEW")) return 0;
    p = (u8 *)&C;
    while ((n = cbm_read(2, p, 254)) > 0) p += n;
    cbm_close(2);
    if (memcmp(C.magic, "LU3", 4)) { memset(&C, 0, sizeof C); return 0; }
    makekeys();
    settled = 1;
    return 1;
}

/* ---- names ---------------------------------------------------------------- */
static Mark *byh(u16 h)
{
    static Mark *m, *e;
    e = C.mark + C.nmark;
    for (m = C.mark; m < e; ++m) if (!m->num && m->h == h) return m;
    return 0;
}
static const char *nameof(u16 h) { static Mark *m; m = byh(h); return m ? m->name : "On the road"; }
static Mark *byname(const char *s)
{
    static Mark *m, *e; static u8 n;
    e = C.mark + C.nmark; n = strlen(s);
    if (!n) return 0;
    for (m = C.mark; m < e; ++m) if (!m->num && !strcmp(m->name, s)) return m;
    for (m = C.mark; m < e; ++m) if (!m->num && !strncmp(m->name, s, n)) return m;
    return 0;
}
static void learn(const Mark *k)
{
    static Mark *m, *e, *old;
    e = C.mark + C.nmark; old = 0;
    for (m = C.mark; m < e; ++m) {
        if (k->num ? m->num == k->num : (!m->num && m->h == k->h)) break;
        if (!m->num && m->kind != M_OWN && (!old || m->day < old->day)) old = m;
    }
    if (k->kind == M_GONE) {
        if (m < e) { --C.nmark; memmove(m, m + 1, (u8 *)(e - 1) - (u8 *)m); }
        return;
    }
    if (m < e) {
        if (m->day > k->day) return;                 /* older news than we have */
        if (!k->a && !k->num && m->a && k->kind == m->kind) return;   /* hearsay about somewhere we have seen */
    } else if (C.nmark < MAXMARK) ++C.nmark;
    else if (old) m = old;
    else return;
    *m = *k;
}

/* ---- reading a satchel ----------------------------------------------------- */
static u8 *rp;
static u8 g8(void) { return *rp++; }
static u16 g16(void) { static u16 v; v = rp[0] | (u16)rp[1] << 8; rp += 2; return v; }

static void journal(const u8 *s, u16 n)     /* n includes the closing zero */
{
    static u16 cut;
    while (C.jlen + n + 2 > JSIZE) {
        cut = 3 + strlen((char *)C.j + 2);
        memmove(C.j, C.j + cut, C.jlen - cut);
        C.jlen -= cut;
        C.unread = C.unread > cut ? C.unread - cut : 0;
    }
    C.j[C.jlen] = C.day; C.j[C.jlen + 1] = C.day >> 8;
    memcpy(C.j + C.jlen + 2, s, n);
    C.jlen += n + 2;
}
enum { R_OK, R_BAD, R_OLD, R_NOTOURS, R_GAP };
static u8 satchel(void)                     /* a whole message is in env */
{
    static u16 ser; static u8 n, i, gap; static Mark k, *m;
    if (envlen < 40 || env[0] != 2) return R_NOTOURS;
    if (env[1] != C.key[0] || env[2] != C.key[1]) return R_NOTOURS;
    ctr(); mactag();
    if (memcmp(t, env + 3, 8)) return R_BAD;
    env[envlen] = 0;
    if (env[11] != 2) return R_BAD;
    rp = env + 12;
    ser = g16();
    if (ser <= C.serial) return R_OLD;
    gap = C.serial && ser != C.serial + 1;
    C.serial = ser;
    C.day = g16(); C.ack = g16();
    if (C.ack > C.seq) C.seq = C.ack;      /* a new disk for an old war: carry on numbering */
    C.seat = g16(); C.pop = g16(); C.food10 = g16();
    C.scrap = g16(); C.arms = g16(); C.horses = g16(); C.guard = g16(); C.walls = g8();
    for (i = 0; i < 4; ++i) C.work[i] = g8();
    C.ships = g8(); memset(C.guns, 0, sizeof C.guns + sizeof C.rounds);
    for (n = g8(); n; --n) { i = g8(); if (i > NMAKE) i = 0; C.guns[i] = g16(); C.rounds[i] = g16(); }
    C.renown = g16(); C.rank = g8(); C.of = g8(); C.amb = g8(); C.amb_n = g16(); C.amb_now = g16();
    if (C.unread == 0xFFFF) C.unread = C.jlen;
    for (n = g8(); n; --n) {
        k.kind = g8(); k.num = g8(); k.h = g16(); k.day = g16(); k.a = g16(); k.b = g16();
        i = g8(); memcpy(k.name, rp, i); k.name[i] = 0; rp += i;
        learn(&k);
    }
    if ((m = byh(C.seat)) != 0) { m->a = C.pop; m->b = C.food10; m->day = C.day; }   /* you live there */
    for (n = g8(); n; --n) {
        ser = strlen((char *)rp) + 1;
        journal(rp, ser);
        rp += ser;
    }
    return gap ? R_GAP : R_OK;
}
static const char *const verdict[] = {
    "read.", "does not open. Wrong codebook?", "is old news.", "is not for us.", "read. One before it is missing!" };

static u8 got;
static void finish(void)
{
    static u8 r;
    inmsg = 0;
    r = satchel();
    if (r == R_OLD) return;                 /* report disks repeat themselves, in case one went astray */
    if (r == R_OK || r == R_GAP) ++got;
    if (row > 22) { wipe(2, 24); row = 2; }
    at(1, row, "Satchel", INK); at(9, row, verdict[r], r == R_BAD || r == R_GAP ? RED : LGREEN);
    ++row;
}
/* a line has arrived from disk or keyboard; 0 = it does not check */
static u8 feed(void)
{
    static u8 i;
    while (ll && lb[ll - 1] == ' ') --ll;
    lb[ll] = 0;
    for (i = 0; i < ll; ++i) if (lb[i] >= 0x61 && lb[i] < 0x7B) lb[i] -= 0x20;
    if (!ll) return 1;
    if (lb[0] == '+') {
        if (strstr(lb, "LOGISTICA")) startmsg();
        else if (inmsg) finish();
        return 1;
    }
    return inmsg ? codeline() : 1;
}
static void takein(void)
{
    static int n, i; static u8 buf[128], bad;
    bar("Fetch reports"); row = 2; got = 0; inmsg = 0; ll = 0; bad = 0;
    say("Reading INBOX...");
    dos("I0");
    if (!opened("INBOX")) { moan(dosmsg); key(); return; }
    while ((n = cbm_read(2, buf, 128)) > 0)
        for (i = 0; i < n; ++i) {
            if (buf[i] == 13 || buf[i] == 10) {
                if (!feed()) { inmsg = 0; bad = 1; }
                ll = 0;
            } else if (ll < 80) lb[ll++] = buf[i];
        }
    cbm_close(2);
    if (got) save();
    if (bad) moan("A line of INBOX is damaged. Press a key.");
    else say(got ? "Read your reports. Press a key." : "Nothing new. Press a key.");
    key();
}
static void fetch(void)
{
    bar("Fetch reports");
    at(1, 2, "Put in the disk with your reports.", INK);
    foot("Press a key, or Q"); if (key() != 'Q') takein();
}
/* ---- order slips ------------------------------------------------------------ */
typedef struct { u8 v; u16 a, n; } Step;
static struct {
    u8 op, flags; u16 origin, men, arms; u8 carts; u16 cargo, guns, rounds; u8 make, fdays, pack;
    char text[LETTER + 1]; u8 n; Step st[MAX_STEPS]; u8 num, work[4]; u16 deal; u8 what;
} D;
static u8 *wp;
static void p8(u8 v) { *wp++ = v; }
static void p16(u16 v) { *wp++ = v; *wp++ = v >> 8; }
static void ptext(const char *s) { static u8 n; n = strlen(s); p8(n); memcpy(wp, s, n); wp += n; }

static void cleardraft(void)
{
    memset(&D, 0, sizeof D);
    D.op = OP_SEND; D.origin = C.seat; D.men = 1;
}
static void showstep(const Step *s)
{
    outs(verbs[s->v]);
    if (s->v == GO) outs(nameof(s->a));
    else if (s->v == HEAD) outs(dirs[s->a - 1]);
    if (s->v == HEAD || s->v == WAIT || s->v == HOLD || s->v == DIG) { out(' '); outn(s->n); outs(s->n == 1 ? " day" : " days"); }
    else if (s->v == DROP) { if (s->n) outn(s->n); else outs("all we can"); }
    else if (s->v == OFFER || s->v == FOR) {
        outn(s->n); out(' ');
        if ((u8)s->a >> 4) { outs(makes[(u8)s->a >> 4]); out(' '); }
        outs(goods[s->a & 15]);
        if (s->a >> 8) { outs(", every "); outn(s->a >> 8); outs(" days"); }
    }
    else if (s->v == TALK && s->n) { outs(", give "); outn(s->n); }
}
static void showparty(void)
{
    outn(D.men); outs(D.men == 1 ? " man" : " men");
    if (D.arms) { outs(", "); outn(D.arms); outs(" arms"); }
    if (D.carts) { outs(", "); outn(D.carts); outs(" carts"); }
    if (D.cargo) { outs(", "); outn(D.cargo); outs(" food"); }
    if (D.fdays) { outs(", "); outn(D.fdays); outs(" days' food each"); }
    if (D.guns || D.rounds) {
        outs(", "); outn(D.guns); out(' '); if (D.make) { outs(makes[D.make]); out(' '); }
        outs("guns, "); outn(D.rounds); outs(" rounds");
    }
    if (D.flags & F_LEAD) outs(", and you");
    if (D.flags & F_SHIP) outs(", by ship");
    if (D.flags & F_HORSE) outs(", mounted");
    if (D.flags & F_BOAT) outs(", by boat");
}
static u8 encode(u8 *to)                    /* D to wire form; returns length */
{
    static u8 i;
    wp = to;
    p8(D.op); p8(D.flags | (D.pack > 2 ? (D.pack - 2) << 5 : 0));
    if (D.op == OP_SPREAD) return wp - to;
    if (D.op == OP_DEAL) { p16(D.deal); p8(D.what); return wp - to; }
    if (D.op == OP_WORK) { p16(D.origin); for (i = 0; i < 4; ++i) p8(D.work[i]); return wp - to; }
    if (D.op == OP_RECALL) p8(D.num);
    else { p16(D.origin); p16(D.men); p16(D.arms); p8(D.carts); p16(D.cargo + (D.fdays > 2 ? D.men * (D.fdays - 2) : 0)); p16(D.guns); p16(D.rounds); p8(D.make); ptext(D.text); }
    p8(D.n);
    for (i = 0; i < D.n; ++i) { p8(D.st[i].v); p16(D.st[i].a); p16(D.st[i].n); }
    return wp - to;
}
static void decode(u8 *from)                /* and back, for the list */
{
    static u8 i;
    memset(&D, 0, sizeof D);
    rp = from;
    D.op = g8(); D.flags = g8(); D.pack = 2 + (D.flags >> 5);
    if (D.op == OP_WORK) { D.origin = g16(); for (i = 0; i < 4; ++i) D.work[i] = g8(); return; }
    if (D.op == OP_AMBITION || D.op == OP_SPREAD) return;
    if (D.op == OP_DEAL) { D.deal = g16(); D.what = g8(); return; }
    if (D.op == OP_RECALL) D.num = g8();
    else {
        D.origin = g16(); D.men = g16(); D.arms = g16(); D.carts = g8(); D.cargo = g16();
        D.guns = g16(); D.rounds = g16(); D.make = g8();
        i = g8(); memcpy(D.text, rp, i); rp += i;
    }
    D.n = g8();
    for (i = 0; i < D.n; ++i) { D.st[i].v = g8(); D.st[i].a = g16(); D.st[i].n = g16(); }
}
static u8 enqueue(u8 n)                     /* order is in env[0..n-1] */
{
    if (C.nq >= 12 || C.qlen + n + 1 > QSIZE) { moan("The satchel is full. Seal it first."); key(); return 0; }
    C.q[C.qlen] = n; memcpy(C.q + C.qlen + 1, env, n);
    C.qlen += n + 1; ++C.nq;
    return 1;
}

/* the order language. next() cuts the line into words in w. */
static const char *lp;
static char w[42];
static u8 next(void)
{
    static u8 n;
    while (*lp == ' ' || *lp == ',' || *lp == '.') ++lp;
    n = 0;
    while (*lp && *lp != ' ' && *lp != ',') w[n++] = *lp++;
    if (n && w[n - 1] == '.') --n;
    w[n] = 0;
    return n;
}
static u8 is(const char *s) { return !strcmp(w, s); }
static u8 starts(const char *s) { return !strncmp(w, s, strlen(s)); }
static u8 same(const char *s)               /* the word, whatever its case */
{
    static u8 i;
    for (i = 0; w[i] && s[i]; ++i) if ((w[i] & 0xDF) != (s[i] & 0xDF)) return 0;
    return w[i] == s[i];
}
static u8 isnum(void) { return w[0] >= '0' && w[0] <= '9'; }
static u16 number(void)
{
    static u32 v; v = strtoul(w, 0, 10); return v > 65535UL ? 65535U : (u16)v;
}
static u8 compass(void)                     /* reads a direction, 1-8, or 0 */
{
    static u8 ns, ew; static const char *back, *r;
    ns = ew = 0; r = w;
    if (!strncmp(w, "NORTH", 5)) { ns = 1; r = w + 5; } else if (!strncmp(w, "SOUTH", 5)) { ns = 2; r = w + 5; }
    else if ((w[0] == 'N' || w[0] == 'S') && (!w[1] || !w[2])) { ns = w[0] == 'N' ? 1 : 2; r = w + 1; }
    if (*r == '-') ++r;
    if (ns && !*r) {                        /* NORTH EAST as two words */
        back = lp; next(); r = w;
        if (strcmp(w, "EAST") && strcmp(w, "WEST")) { lp = back; r = ""; }
    }
    if (!strcmp(r, "EAST") || !strcmp(r, "E")) ew = 1;
    else if (!strcmp(r, "WEST") || !strcmp(r, "W")) ew = 2;
    else if (*r) return 0;
    if (ns == 1) return ew == 1 ? 2 : ew == 2 ? 8 : 1;
    if (ns == 2) return ew == 1 ? 4 : ew == 2 ? 6 : 5;
    return ew == 1 ? 3 : ew == 2 ? 7 : 0;
}
static Mark *place(void)                    /* the rest of the line is a name */
{
    static const char *back;
    back = lp; next();
    if (!is("TO")) lp = back;
    while (*lp == ' ') ++lp;
    return byname(lp);
}
static const char *step(u8 v, u16 a, u16 n)
{
    if (D.n >= MAX_STEPS) return "The slip is full.";
    if (D.n && D.st[D.n - 1].v == RETURN) return "They are already told to return.";
    if (v != FOR && D.n && D.st[D.n - 1].v == OFFER) return "First say what it is FOR.";
    D.st[D.n].v = v; D.st[D.n].a = a; D.st[D.n].n = n; ++D.n;
    return 0;
}
static const char *days(u8 v, u16 a)        /* optional FOR n DAYS */
{
    next(); if (is("FOR")) next();
    return step(v, a, isnum() ? number() : 1);
}
static u8 gk; static u16 gn;
static const char *good(void)               /* "500 AMERICAN ROUNDS" to gk, gn */
{
    static u8 i, mk;
    next(); if (!isnum() || !(gn = number())) return "How much of it?";
    next(); mk = 0;
    for (i = NMAKE; i; --i) if (same(makes[i])) { mk = i; next(); break; }
    if (is("FOOD") || starts("RATION")) gk = 1; else if (starts("SCRAP")) gk = 2; else if (starts("ARM")) gk = 3;
    else if (starts("GUN")) gk = 4; else if (starts("ROUND")) gk = 5;
    else return "Food, scrap, arms, guns or rounds?";
    if (gk > 3) {
        if (!mk) return "Whose make? AMERICAN, LATIN, EUROPEAN..";
        gk |= mk << 4;
    }
    return 0;
}
static const char *parse(void)              /* line -> D; returns a complaint or 0 */
{
    static u8 d; static u16 n; static Mark *m; static Step *s; static const char *e;
    lp = line;
    if (!next()) return 0;
    if (isnum()) {                          /* "6 DAYS" completes the step above */
        n = number(); next();
        if (starts("DAY") && D.n) {
            s = D.st + D.n - 1;
            if (s->v == HEAD || s->v == WAIT || s->v == HOLD || s->v == DIG) { s->n = n; return 0; }
        }
        return "Days of what?";
    }
    if (is("GO") || is("GOTO")) {
        if (!(m = place())) return "No one has heard of that place.";
        return step(GO, m->h, 0);
    }
    if (is("HEAD") || is("WALK") || is("MARCH") || is("RIDE") || is("SAIL")) {
        next(); if (!(d = compass())) return "Head which way?";
        return days(HEAD, d);
    }
    if (is("WAIT")) return days(WAIT, 0);
    if (is("HOLD") || is("GUARD")) return days(HOLD, 0);
    if (is("DIG") || is("SCAVENGE")) return days(DIG, 0);
    if (is("DROP") || is("BURY") || is("UNLOAD")) { next(); return step(DROP, 0, isnum() ? number() : 0); }
    if (is("TALK")) return step(TALK, 0, 0);
    if (is("GIVE")) { next(); if (!isnum()) return "Give how much?"; return step(TALK, 0, number()); }
    if (is("STORM") || is("ATTACK")) return step(STORM, 0, 0);
    if (is("RAID")) return step(RAID, 0, 0);
    if (is("RETURN") || is("HOME")) return step(RETURN, 0, 0);
    if (is("SETTLE")) {
        while (*lp == ' ') ++lp;
        if (*lp) { strncpy(D.text, lp, 14); D.text[14] = 0; }
        return step(SETTLE, 0, 0);
    }
    if (is("SAY")) {                        /* a letter grows a line at a time */
        while (*lp == ' ') ++lp;
        d = strlen(D.text);
        if (d + strlen(lp) + 1 > LETTER) return "There is no more room on the paper.";
        if (d) D.text[d++] = ' ';
        strcpy(D.text + d, lp); return 0;
    }
    if (is("WRITE") || is("LETTER")) {      /* there, hand it over, and home */
        if (!(m = place())) return "No one has heard of that place.";
        if (D.n + 3 > MAX_STEPS) return "The slip is full.";
        step(GO, m->h, 0); step(TALK, 0, 0); return step(RETURN, 0, 0);
    }
    if (is("OFFER")) {                      /* OFFER this FOR that EVERY so often: one line or three */
        if ((e = good()) != 0) return e;
        if (D.n + 2 > MAX_STEPS) return "The slip is full.";
        if ((e = step(OFFER, gk, gn)) != 0 || !next()) return e;
    }
    if (is("FOR")) {
        if (!D.n || D.st[D.n - 1].v != OFFER) return "OFFER something first.";
        if ((e = good()) != 0) return e;
        if ((e = step(FOR, gk, gn)) != 0 || !next()) return e;
    }
    if (is("EVERY")) {
        next(); n = isnum() ? number() : 0;
        if (!n || n > 255) return "EVERY how many DAYS?";
        for (d = D.n; d; --d) if (D.st[d - 1].v == OFFER) { s = D.st + d - 1; s->a = (s->a & 0xFF) | n << 8; return 0; }
        return "OFFER something first.";
    }
    if (is("ACCEPT") || is("END")) {
        d = is("END"); next(); if (!isnum()) return "Which bargain? Give its number.";
        D.op = OP_DEAL; D.deal = number(); D.what = d ? 2 : 1; return 0;
    }
    if (is("FROM")) {
        if (!(m = place()) || m->kind != M_OWN) return "That is not a place of yours.";
        D.origin = m->h; return 0;
    }
    if (is("BOARD")) return step(BOARD, 0, 0);
    if (is("ARM") || is("DELIVER")) return step(ARM, 0, 0);
    if (is("LEAD") || is("I")) { D.flags |= F_LEAD; return 0; }
    if (is("TELL")) { D.op = OP_SPREAD; return 0; }
    if (is("BAND")) {                       /* new orders for people already out */
        next(); n = number();
        for (m = C.mark; m < C.mark + C.nmark; ++m) if (m->num && m->num == n && m->kind == M_BAND) break;
        if (!n || m == C.mark + C.nmark) return "No such band on the list.";
        D.op = OP_RECALL; D.num = n; return 0;
    }
    if (is("WORK")) {
        n = 0;
        for (d = 0; d < 4; ++d) { next(); if (!isnum()) return "WORK fields scrap arms walls, tenths"; D.work[d] = number(); n += D.work[d]; }
        if (n != 10) return "The four shares must add up to 10.";
        D.op = OP_WORK; return 0;
    }
    if (is("TAKE")) {
        for (;;) {
            n = 0; if (!next()) return 0;
            if (is("AND") || is("A")) continue;
            if (isnum()) { n = number(); next(); }
            if (starts("MEN") || is("MAN")) D.men = n ? n : 1;
            else if (starts("ARM")) D.arms = n;
            else if (starts("CART")) D.carts = n > 255 ? 255 : n;
            else if (is("FOOD") || starts("RATION")) D.cargo = n;
            else if (starts("DAY")) {                       /* TAKE 6 DAYS FOOD: on each back */
                if (n < 2 || n > 10) return "A back carries 2 to 10 days' food.";
                D.fdays = n; next(); if (!is("FOOD") && !w[0]) return 0;
            }
            else if (starts("HORSE")) D.flags |= F_HORSE;
            else if (starts("BOAT") || starts("RAFT")) D.flags |= F_BOAT;
            else if (starts("SHIP")) D.flags |= F_SHIP;
            else if (starts("GUN") || starts("RIFLE")) D.guns = n;
            else if (starts("ROUND") || starts("BULLET") || starts("AMMO")) D.rounds = n;
            else {
                for (d = NMAKE; d; --d) if (same(makes[d])) break;
                if (!d) return "Take men arms carts food guns rounds...";
                D.make = d; if (!n) continue;
                next();
                if (starts("GUN") || starts("RIFLE")) D.guns = n; else if (starts("ROUND")) D.rounds = n; else return "Guns or rounds?";
            }
        }
    }
    if (is("PACK")) {                       /* food for the man who takes this order there */
        next(); n = isnum() ? number() : 0;
        if (n < 2 || n > 9) return "Pack him 2 to 9 days' food.";
        D.pack = n; return 0;
    }
    if (is("RIDER")) { D.flags |= F_RIDER; return 0; }
    if (is("UNDO")) { if (D.n) --D.n; return 0; }
    if (is("CLEAR")) { cleardraft(); return 0; }
    return "They do not understand. Try HELP.";
}
static void help2(void)
{
    bar("Letters, trade and the rest");
    top = 2; bottom = 24; row = 2; tx = wl = 0; ink = INK;
    outs("A letter: write as many SAY lines as you need, 160 letters in all.\n\n");
    ink = HOT; outs("WRITE TO PRAGUE\nSAY SEND ME BREAD.\nSAY I WILL SEND YOU IRON.\n\n"); ink = INK;
    outs("A bargain with another warlord. Leave out EVERY to trade just once.\n\n");
    ink = HOT; outs("GO TO PRAGUE\nOFFER 500 LATIN ROUNDS\nFOR 200 FOOD\nEVERY 30 DAYS\n\n"); ink = INK;
    outs("ACCEPT 3 agrees to one. END 3 stops it.\n\nLEAD: you go too. TELL ALL where you are. FROM another town. "
         "BAND 12: new orders for people out. WORK 7 1 1 1: hands. RIDER: word by horse. PACK 6: more food for him.");
    flushword(); foot("Press a key."); key();
}
static void help(void)
{
    bar("How to write a slip");
    top = 2; bottom = 24; row = 2; tx = wl = 0; ink = INK;
    outs("One step on each line, in order.\n\n");
    ink = HOT;
    outs("GO TO PRAGUE\nHEAD EAST\n6 DAYS\nRETURN\n");
    ink = INK;
    outs("\nWAIT, HOLD or DIG: add days. DROP 100 buries food or unloads it. GIVE 50 or TALK to win a town. "
         "STORM, RAID, SETTLE and a name, SAY a letter, BOARD a ship, ARM a town with your guns.\n"
         "\nTAKE 20 MEN 5 CARTS 200 FOOD, or 6 DAYS FOOD each; 10 GUNS 500 ROUNDS, HORSES, BOAT, SHIP. "
         "\n\nUNDO CLEAR NAMES DONE");
    flushword(); foot("SPACE for letters, trade and the rest."); if (key() == ' ') help2();
}
static void names(void);
static void compose(void)
{
    static u8 i; static const char *e; static u8 redraw;
    cleardraft(); redraw = 1; e = 0;
    for (;;) {
        if (redraw) {
            bar("An order slip"); at(26, 0, "HELP", WHITE); for (i = 26; i < 30; ++i) SCR[i] |= 0x80;
            top = 2; bottom = 22; row = 2; tx = wl = 0; ink = CYAN;
            if (D.op == OP_RECALL) { outs("To band "); outn(D.num); }
            else if (D.op == OP_DEAL) { outs(D.what == 1 ? "Accept bargain " : "End bargain "); outn(D.deal); }
            else if (D.op == OP_SPREAD) outs("Messengers to every town and band you have, to say where you are.");
            else if (D.op == OP_WORK) { outs(nameof(D.origin)); outs(": set hands to work, tenths:"); }
            else { outs(nameof(D.origin)); outs(" sends "); showparty(); }
            if (D.flags & F_RIDER) outs(" (by rider)");
            if (D.pack > 2) { outs(" (messenger packs "); outn(D.pack); outs(" days' food)"); }
            flushword(); row += 2; tx = 0; ink = HOT;
            if (D.op == OP_WORK) {
                outs("fields "); outn(D.work[0]); outs(" scrap "); outn(D.work[1]);
                outs(" arms "); outn(D.work[2]); outs(" walls "); outn(D.work[3]); flushword();
            } else {
                for (i = 0; i < D.n; ++i) { outn(i + 1); out(' '); showstep(D.st + i); flushword(); newline(); }
                if (D.text[0]) { ink = PINK; outs("\""); outs(D.text); outs("\""); flushword(); }
            }
            ink = INK;
            if (e) moan(e); else foot("Type a step, or DONE. Left arrow quits.");
            redraw = 0;
        }
        at(1, 22, ">", GREEN);
        if (!ask(3, 22, 36)) return;
        e = 0; redraw = 1;
        if (!strcmp(line, "HELP")) help();
        else if (!strcmp(line, "NAMES")) names();
        else if (!strcmp(line, "DONE")) {
            if (D.op != OP_WORK && D.op != OP_SPREAD && D.op != OP_DEAL && !D.n) { e = "The slip is blank."; continue; }
            if (D.n && D.st[D.n - 1].v == OFFER) { e = "First say what it is FOR."; continue; }
            if (D.op == OP_SEND && D.st[0].v != GO && D.st[0].v != HEAD) { e = "Begin with GO TO or HEAD."; continue; }
            if (enqueue(encode(env))) beep(40, 8);
            return;
        } else e = parse();
    }
}

static u8 *slipat(u8 i) { static u8 *p; p = C.q; while (i--) p += *p + 1; return p; }
static void showslip(u8 *p)
{
    static u8 i;
    if (p[1] == OP_AMBITION) {
        outs("Ambition: ");
        if (p[3] == 1) { outs("feed "); outn(p[4] | (u16)p[5] << 8); outs(" souls"); }
        else if (p[3] == 2) { outs("hold "); outn(p[4] | (u16)p[5] << 8); outs(" places"); }
        else {
            outs(p[3] == 3 ? "the road to " : "rule ");
            for (i = 0; i < p[6]; ++i) out(p[7 + i]);
        }
        return;
    }
    decode(p + 1);
    if (D.op == OP_WORK) {
        outs(nameof(D.origin)); outs(" works");
        for (i = 0; i < 4; ++i) { out(' '); outn(D.work[i]); }
        return;
    }
    if (D.op == OP_DEAL) { outs(D.what == 1 ? "Accept bargain " : "End bargain "); outn(D.deal); return; }
    if (D.op == OP_SPREAD) { outs("Tell everyone where you are"); return; }
    if (D.op == OP_RECALL) { outs("Band "); outn(D.num); }
    else { outs(nameof(D.origin)); outs(": "); showparty(); }
    for (i = 0; i < D.n; ++i) { outs(i ? ", " : ": "); showstep(D.st + i); }
    if (D.text[0]) outs(". With a letter.");
}
static void seal(void);
static void orders(void)
{
    static u8 i, k, *p, dirty;
    dirty = 0;
    for (;;) {
        bar("Orders");
        top = 2; bottom = 23; row = 2; tx = wl = 0; ink = INK;
        if (!C.nq) outs("No slips written. Orders for your seat are obeyed the day the server reads them. Orders for anywhere else walk there first.");
        for (i = 0; i < C.nq; ++i) {
            ink = HOT; out('A' + i); out(' '); flushword(); ink = INK;
            showslip(slipat(i)); flushword(); newline();
        }
        flushword(); ink = INK;
        foot("N new  D drop one  S seal them  Q");
        k = key();
        if (k == 'N') { i = C.nq; compose(); if (C.nq != i) dirty = 1; }
        else if (k == 'D' && C.nq) {
            foot("Tear up which slip?");
            k = key() - 'A';
            if (k < C.nq) {
                p = slipat(k); i = *p + 1;
                memmove(p, p + i, C.q + C.qlen - p - i);
                C.qlen -= i; --C.nq; dirty = 1;
            }
        } else if (k == 'S') { if (C.nq) { seal(); return; } }
        else if (k == 'Q' || k == K_BACK) { if (dirty) save(); return; }
    }
}

/* ---- ambition ----------------------------------------------------------------- */
static void ambition(void)
{
    static u8 k; static u16 n;
    bar("Ambition");
    top = 2; bottom = 24; row = 2; tx = wl = 0; ink = INK;
    outs("What will they say you did? Reach further and it is worth more. Giving one up costs you.\n\n");
    ink = HOT;
    outs("B Bread: feed so many souls\nC Crown: hold so many places\nR Road: a man walks to a far\n");
    outs("  city and comes home alive\nT Throne: rule a named city\n");
    ink = INK;
    outs("\nAny name from the old world will do.\n"); flushword();
    foot("Choose, or Q");
    k = key();
    wp = env; p8(OP_AMBITION); p8(0);
    if (k == 'B' || k == 'C') {
        at(1, 18, k == 'B' ? "How many souls?" : "How many places?", INK);
        if (!ask(19, 18, 5)) return;
        n = strtoul(line, 0, 10); if (!n) return;
        p8(k == 'B' ? 1 : 2); p16(n); ptext("");
    } else if (k == 'R' || k == 'T') {
        at(1, 18, "Which city?", INK);
        if (!ask(14, 18, 14) || !line[0]) return;
        p8(k == 'R' ? 3 : 4); p16(0); ptext(line);
    } else return;
    if (enqueue(wp - env)) { save(); say("It goes with your next orders. Press."); key(); }
}

/* ---- sealing and sending ------------------------------------------------------- */
static u16 bp; static u8 bl;
static u8 b32(void)                         /* next 5 bits of env */
{
    static u8 v; static u16 x;
    x = (u16)env[bp] << 8 | (bp + 1 < envlen ? env[bp + 1] : 0);
    v = (x >> (11 - bl)) & 31;
    bl += 5; if (bl >= 8) { bl -= 8; ++bp; }
    return v;
}
static u8 nextline(void)                    /* one armoured line into lb */
{
    static u8 i, v;
    if (bp >= envlen) return 0;
    ll = 0; ca = lineno % 31; cb = 0;
    for (i = 0; i < 30 && bp < envlen; ++i) {
        if (i && i % 5 == 0) lb[ll++] = ' ';
        v = b32(); check(v); lb[ll++] = alpha[v];
    }
    lb[ll++] = ' '; lb[ll++] = alpha[ca]; lb[ll++] = alpha[cb]; lb[ll] = 0;
    ++lineno;
    return 1;
}
static void rewind_(void) { bp = 0; bl = 0; lineno = 1; }
#define TOPLINE "+++ LOGISTICA ULTIMA"
#define ENDLINE "+++ ENDS"
static void emit(u8 lfn)
{
    static const char cr = 13;
    rewind_();
    cbm_write(lfn, TOPLINE, 20); cbm_write(lfn, &cr, 1);
    while (nextline()) { lb[ll++] = 13; cbm_write(lfn, lb, ll); }
    cbm_write(lfn, ENDLINE, 8); cbm_write(lfn, &cr, 1);
}
static void seal(void)
{
    static u8 i, *p; static u16 u;
    bar("Seal your orders");
    mine();
    say("Coding...");
    env[0] = 1; env[1] = C.key[0]; env[2] = C.key[1];
    wp = env + 11;
    p8(2); u = ++C.seq; p16(u); p8(C.nq);
    for (p = C.q, i = 0; i < C.nq; ++i) { memcpy(wp, p + 1, *p); wp += *p; p += *p + 1; }
    envlen = wp - env;
    mactag(); memcpy(env + 3, t, 8); ctr();
    say("Writing OUTBOX...");
    if (create("OUTBOX")) { cbm_close(2); moan(dosmsg); key(); --C.seq; return; }
    emit(2); cbm_close(2);
    if (dos("")) { moan(dosmsg); key(); --C.seq; return; }
    C.nq = 0; C.qlen = 0;
    save();
    beep(50, 10);
    at(1, 2, "Sealed. Your orders are on this disk", INK);
    at(1, 3, "as OUTBOX.", INK);
    at(1, 5, "Email the disk to the server.", HOT);
    say("Press a key."); key();
}

/* ---- reports --------------------------------------------------------------------- */
static u16 after(u16 i) { return i + 3 + strlen((char *)C.j + i + 2); }
static void reports(void)
{
    static u16 i, j, k; static u8 c, fresh, r0;
    i = C.unread == 0xFFFF ? 0 : C.unread;
    if (C.unread == 0xFFFF) for (k = 0; k < C.jlen; k = after(k)) i = k;    /* start at the last one */
    fresh = C.unread != 0xFFFF;
    if (fresh) { C.unread = 0xFFFF; }
    for (;;) {
        bar("Reports"); top = 2; bottom = 23; row = 2; j = i;
        while (j < C.jlen && row < 22) {
            tx = wl = 0; spill = 0; r0 = row; ink = INK;
            unsqueeze(C.j + j + 2);
            if (spill && r0 > 2) { wipe(r0, 24); break; }     /* keep a report in one piece */
            j = after(j); row += 2;
        }
        if (!C.jlen) at(1, 2, "Nobody has come back yet.", INK);
        foot("SPACE on  U back  T top  P print  Q");
        c = key();
        if ((c == ' ' || c == K_DOWN || c == K_RET) && j < C.jlen) i = j;
        else if (c == ' ' || c == 'Q' || c == K_BACK) break;
        else if ((c == 'U' || c == K_UP) && i) { for (k = 0; after(k) < i; k = after(k)) {} i = k; }
        else if (c == 'T') i = 0;
        else if (c == 'P' && C.jlen) {
            if (cbm_open(4, 4, 7, "") || cbm_k_ckout(4)) { cbm_k_clrch(); moan("No printer. Press a key."); key(); }
            else {
                printing = 1;
                for (k = i; k < j; k = after(k)) { tx = wl = 0; unsqueeze(C.j + k + 2); newline(); newline(); }
                printing = 0; cbm_k_clrch();
            }
            cbm_close(4); POKE(0x90, 0);
        }
    }
    if (fresh) save();
}

/* ---- names and the road -------------------------------------------------------------- */
static void names(void)
{
    static u8 page, i, k, n, y, skip; static Mark *m;
    static const char *const kinds[] = { "", "yours", "free", "rival", "depot", "", "", "glass" };
    static const u8 kcol[] = { 0, LGREEN, INK, PINK, CYAN, HOT, HOT, PURPLE };
    page = 0;
    for (;;) {
        bar("Names you know");
        at(1, 1, "place          is     souls food seen", GREEN);
        skip = page * 21; n = 0; y = 2;
        for (k = 1; k < 8; ++k)
            for (i = 0; i < C.nmark; ++i) {
                m = C.mark + i;
                if (m->num || m->kind != k) continue;
                if (n++ < skip || y > 22) continue;
                at(1, y, m->name, kcol[k]); at(16, y, k == M_FREE && !m->a ? (const char *)"?" : kinds[k], kcol[k]);
                if (m->a) {
                    if (k == M_DEPOT) num(30, y, m->a, INK); else num(23, y, m->a, INK);
                    if (k == M_OWN) {
                        if (m->b < 1000) num(29, y, m->b * 10, INK);
                        else { num(29, y, m->b / 100, INK); SCR[y * 40 + (m->b < 10000 ? 31 : 32)] = 11; }   /* 17k */
                    }
                    num(35, y, m->day, DIM);
                } else at(23, y, k == M_RUIN ? "nobody" : "hearsay", DIM);
                ++y;
            }
        foot("SPACE more  R who is on the road  Q");
        k = key();
        if (k == ' ' && n > skip + 21) ++page;
        else if (k == ' ' && page) page = 0;
        else if (k == 'R') {
            bar("Who is on the road");
            at(1, 1, " no  errand      men  due  bound for", GREEN); y = 2;
            for (i = 0; i < C.nmark && y < 23; ++i) {
                m = C.mark + i;
                if (!m->num) continue;
                num(1, y, m->num, INK); at(6, y, m->name, m->b < C.day ? PINK : HOT);
                num(18, y, m->a, INK); num(23, y, m->b, m->b < C.day ? RED : INK);
                if (m->h) at(28, y, nameof(m->h), INK);
                SCR[y * 40 + 39] = 32; ++y;
            }
            if (y == 2) at(1, 2, "Nobody.", INK);
            foot("This is what you were told, not what is."); key();
        } else if (k == 'Q' || k == K_BACK || k == K_RET) return;
    }
}

/* ---- the codebook --------------------------------------------------------------------- */
static u8 codebook(u8 ondisk)               /* ondisk: a first disk brings its own */
{
    static u8 i, n, v, w2[30], nb, o, nk[16]; static u16 b; static int got_;
    if (ondisk) {
        if (!opened("CODEBOOK")) return 0;
        got_ = cbm_read(2, line, 35); cbm_close(2);
        if (got_ < 34) return 0;
        line[34] = 0;
    }
    bar("Your codebook");
    at(1, 2, "Type in the seven groups of letters", INK);
    at(1, 3, "from your commission. To get one, email", INK);
    at(1, 4, "the server: JOIN and the name you want.", INK);
    for (;; ondisk = 0) {
        at(1, 7, ">", GREEN);
        if (ondisk) at(3, 7, line, WHITE);
        else if (!ask(3, 7, 35)) return 0;
        for (n = 0, i = 0; line[i] && n < 30; ++i) {
            if (line[i] == ' ' || line[i] == '-') continue;
            v = val(line[i]); if (v == 255) { n = 99; break; }
            w2[n++] = v;
        }
        ca = cb = 0;
        if (n == 28) { for (i = 0; i < 26; ++i) check(w2[i]); if (ca == w2[26] && cb == w2[27]) break; }
        moan("That is not right. Check it.");
    }
    b = 0; nb = 0; o = 0;
    for (i = 0; i < 26 && o < 16; ++i) { b = b << 5 | w2[i]; nb += 5; if (nb >= 8) { nb -= 8; nk[o++] = b >> nb; } }
    if (!C.magic[0] || nk[0] != C.key[0] || nk[1] != C.key[1]) {     /* somebody else's: a new war */
        if (C.magic[0] && !sure("This ends your old campaign. Sure? Y/N")) return 0;
        memset(&C, 0, sizeof C);
        C.unread = 0xFFFF; settled = 0;
    }                                                               /* else a new book for the same command */
    memcpy(C.key, nk, 16);
    memcpy(C.magic, "LU3", 4);
    makekeys();
    return save();
}

/* ---- the table --------------------------------------------------------------------------- */
static const u8 quad[] = { 32, 126, 124, 226, 123, 97, 255, 236, 108, 127, 225, 251, 98, 252, 254, 160 };
static void big(u8 x, u8 y, const char *s, u8 col)   /* ROM font at half-character pixels */
{
    static u8 r, c, a, b, o, *p; static u16 off;
    for (; *s; ++s, x += 4) {
        rom_glyph(code(*s));
        for (r = 0; r < 4; ++r) {
            a = gl[r * 2]; b = gl[r * 2 + 1];
            off = (y + r) * 40 + x; p = SCR + off;
            for (c = 0; c < 4; ++c) {
                o = (a & 0x80 ? 1 : 0) | (a & 0x40 ? 2 : 0) | (b & 0x80 ? 4 : 0) | (b & 0x40 ? 8 : 0);
                p[c] = quad[o]; COL[off + c] = col; a <<= 2; b <<= 2;
            }
        }
    }
}
static void title(void)
{
    wipe(0, 25);
    big(2, 4, "LOGISTICA", GREEN); big(8, 9, "ULTIMA", LGREEN);
    at(4, 15, "One man. One day. Two days' bread.", LGREY);
    at(12, 18, "Looking for CAMPAIGN", DIM);
}
static void pair(u8 x, u8 y, const char *s, u16 n) { at(x, y, s, INK); num(x + 9, y, n, WHITE); }
static void table(void)
{
    static u8 k; static u16 eat; static Mark *m; static u8 i, out_;
    for (;;) {
        bar("LOGISTICA ULTIMA");
        if (C.serial) {
            at(1, 2, nameof(C.seat), HOT);
            pair(1, 4, "souls", C.pop); pair(1, 5, "guards", C.guard); pair(1, 6, "walls", C.walls);
            pair(20, 4, "scrap", C.scrap); pair(20, 5, "arms", C.arms); pair(20, 6, "horses", C.horses);
            at(1, 7, "rations", INK); { static char b[12]; ultoa((u32)C.food10 * 10, b, 10); at(10, 7, b, WHITE); }
            eat = C.pop + C.guard; eat = eat ? (u32)C.food10 * 10 / eat : 0;
            pair(20, 7, "days", eat); if (eat < 20) COL[7 * 40 + 29] = COL[7 * 40 + 30] = RED;
            at(1, 8, "hands: fields   scrap   arms   walls", DIM);
            num(15, 8, C.work[0], INK); num(23, 8, C.work[1], INK); num(30, 8, C.work[2], INK); num(38, 8, C.work[3], INK);
            top = 0; bottom = 25; row = 9; tx = wl = 0; ink = HOT;
            for (i = 0; i <= NMAKE; ++i) if (C.guns[i] || C.rounds[i]) {
                outn(C.guns[i]); out(' '); outs(makes[i]); outs(" guns "); outn(C.rounds[i]); outs(" rounds. ");
            }
            if (C.ships) outs(C.seat ? "A ship in harbour." : "Your ship.");
            flushword(); if (row < 11) ++row; ++row; tx = 0; ink = CYAN;
            outs("Renown "); outn(C.renown); outs(". You stand "); outn(C.rank); outs(" of "); outn(C.of); outs(".\n");
            if (!C.amb) outs("You have no ambition.");
            else if (C.amb == 1) { outs("Bread: "); outn(C.amb_now); outs(" souls fed of "); outn(C.amb_n); }
            else if (C.amb == 2) { outs("Crown: "); outn(C.amb_now); outs(" places of "); outn(C.amb_n); }
            else outs(C.amb == 3 ? "The long road is not yet walked." : "The throne is not yet yours.");
            flushword(); ink = INK;
        } else at(1, 2, "No reports yet. Fetch your first.", HOT);
        for (out_ = 0, i = 0, m = C.mark; i < C.nmark; ++i, ++m) if (m->num) ++out_;
        at(1, 15, "O  ORDERS", WHITE);
        if (C.nq) { num(17, 15, C.nq, HOT); at(20, 15, "waiting to be sealed", INK); }
        else if (C.ack < C.seq) at(17, 15, "last ones not yet read", DIM);
        at(1, 16, "R  REPORTS", WHITE); if (C.unread != 0xFFFF && C.unread < C.jlen) at(17, 16, "unread", HOT);
        at(1, 17, "A  AMBITION", WHITE);
        at(1, 19, "N  names you know, and the road", INK); if (out_) { num(34, 19, out_, INK); at(37, 19, "out", INK); }
        at(1, 20, "F  fetch reports from a disk", INK);
        at(1, 21, "C  change codebook", DIM);
        k = key();
        if (k == 'O') orders(); else if (k == 'R') reports(); else if (k == 'A') ambition();
        else if (k == 'N') names(); else if (k == 'F') fetch(); else if (k == 'C') codebook(0);
    }
}

int main(void)
{
    static u8 i; static const char *p;
    POKE(0xD020, 0); POKE(0xD021, 0);
    POKE(0x0291, 0x80);                     /* no font flipping with SHIFT + C= */
    font_on();
    if (PEEK(0xBA) >= 8) dev = PEEK(0xBA);
    cbm_open(15, dev, 15, "");
    for (p = phrases, i = 0; i < NPHRASE; ++i) { phr[i] = p - phrases; while (*p != 1) ++p; ++p; }
    title();
    if (!load()) {
        if (codebook(1)) takein();
        else while (!codebook(0)) {}
    }
    table();
    return 0;
}
