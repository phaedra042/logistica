# Protocol

The client never receives a coordinate, a distance as data, or a server cell
number. A place is a **handle**, a number private to one warlord, given out in the
order he hears of places. The server resolves it. Geography exists only in the
prose of reports.

All integers are little-endian.

## Disks

Everything travels on a 35-track `.d64` image, usually attached to an email.

| disk | files |
|---|---|
| first, from the server | `LOGISTICA` (prg), `CODEBOOK`, `INBOX` |
| reports, from the server | `INBOX` |
| orders, to the server | the player's own disk; only `OUTBOX` is read |

`CODEBOOK` is one line, as typed. `INBOX` and `OUTBOX` are one or more armoured
messages. All three are SEQ files in PETSCII: capitals, digits and punctuation, a
carriage return after each line. The server also reads shifted PETSCII and ASCII.
Report disks repeat satchels the player may have missed, so skip any serial number
already read. Every disk has a different ID, because a 1541 tells disks apart by
nothing else. The server still accepts armoured text in the body of an email.

## Armour

    +++ LOGISTICA ULTIMA
    040G0 BY3J6 2N1Z0 2Q24G VR0TA ER63E X1
    ...
    +++ ENDS

Base 32, alphabet `0123456789ABCDEFGHJKMNPQRSTVWXYZ`, 30 characters a line. On
reading, O is 0 and I or L is 1. The last two characters check the line: `a`
starts at line number mod 31 (from 1), `b` at 0; for each character value `v`,
`a = (a+v) mod 31`, `b = (b+a) mod 31`. Anything outside the `+++` lines is ignored,
as are leading `>` marks.

## Envelope

`kind u8` (1 orders, 2 report), `warlord u16`, `tag 8 bytes`, ciphertext.

Speck64/128 in SIV mode. From the 16-byte codebook key, encrypt the blocks
`i,0,0,0,0,0,0,0` for i = 0..3; blocks 0-1 are the MAC key, 2-3 the encryption key.
The tag is CBC-MAC over `kind, warlord, length u16, 0,0,0` and then the zero-padded
text. The keystream for block i is the encryption of the tag with its first u16
XORed with i. In a block, bytes 0-3 are Speck's y and 4-7 its x.

The codebook is `warlord u16` + 14 secret bytes in base 32, plus two check
characters as for line 0. It travels on the first disk and in the letter with it. This is a cipher for
a game: good enough that rivals cannot forge orders, not meant for real secrets.

Order messages carry a sequence number and each one counts once, whoever
mails it. The `From:` address is never trusted.

## Orders

`version u8 = 2`, `seq u16`, `count u8`, then for each order `op u8`, `flags u8`
(1 horses, 2 raft, 4 courier rides, 8 ship, 16 the warlord goes too; the top three bits are days of food past two for the
messenger who carries the order) and:

| op | body |
|---|---|
| 1 send | origin u16, men u16, arms u16, carts u8, cargo u16, guns u16, rounds u16, make u8 (0 = steward's choice), text (u8 length), steps |
| 2 work | origin u16, 4 x u8 tenths: fields, scrap, arms, walls |
| 3 band | band number u8, steps |
| 4 ambition | kind u8 (1 bread, 2 crown, 3 road, 4 throne), n u16, name (u8 length) |
| 5 tell everyone where I am | nothing |
| 6 bargain | number u16, u8: 1 accept, 2 end |

Steps: count u8 (at most 12), then `verb u8, a u16, n u16`. Text is at most 160 bytes. Verbs 1-15: go (a = handle),
head (a = 1-8 clockwise from north, n days), wait, drop (n), talk (n = gift),
storm, raid, hold, dig, settle, return, board, arm,
offer, for. Offer and for come in pairs: a = goods (1 food, 2 scrap, 3 arms, 4 guns, 5 rounds) +
16 x make + 256 x days between caravans (offer only), n = how much. Makes 1-6: American, Latin,
European, African, Asian, Pacific.

## Reports

`version u8`, `serial u16`, `day u16`, `last orders seq u16`, then the seat's books:
handle, souls, food/10, scrap, arms, horses, guard (u16 each); walls, four work
shares and ships in harbour (u8); a count (u8) of `make u8, guns u16, rounds u16`; renown u16; rank, of, ambition kind (u8); ambition n and progress (u16).
On the road the seat's handle is 0 and the books are the band's.

Then `count u8` marks: `kind u8, number u8, handle u16, day u16, a u16, b u16, name`.

| kind | a | b |
|---|---|---|
| 0 gone: strike this party number | | |
| 1 yours | souls | food/10 |
| 2 free (a = 0: hearsay) | souls | fighters |
| 3 rival | souls | |
| 4 depot | rations | |
| 5 band, 6 courier | men | day due |
| 7 glass | | |

Then `count u8` texts, each ending in 0. Bytes 128 up are entries in
`data/phrases.txt`; both ends must be built from the same file.
