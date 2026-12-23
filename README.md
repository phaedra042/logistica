# LOGISTICA ULTIMA

A play-by-email game of survival and supply after the end of everything.
The server is Python, the world is a Postgres database, and the client is a
Commodore 64.

**Orders. Reports. Ambition.** You are a warlord with one town and no map.
A turn is one day: as far as a person walks with two days' food on their back.
You send people out with written orders. If they live, they come home and tell
you what they saw. Nothing else ever tells you anything.

| | |
|---|---|
| `docs/MANUAL.md` | how to play; give this to players |
| `docs/PROTOCOL.md` | the coded message, byte by byte |
| `server/logistica/rules.py` | every number you might want to tune |
| `build/logistica.d64` | the game disk |

## Running a server

Needs Python 3.11+, PostgreSQL 14+ and a mailbox of its own.

    pip install -r server/requirements.txt
    createdb logistica
    export PYTHONPATH=server
    export LOGISTICA_DB="dbname=logistica"
    export LOGISTICA_FROM="warlords@example.org"
    export LOGISTICA_IN="imaps://user:pass@mail.example.org/INBOX"
    export LOGISTICA_OUT="smtps://user:pass@mail.example.org"
    python -m logistica newworld

Percent-encode odd characters in the password. `maildir:/path` works for both
directions too, for a local mail server or for trying things out.

Then two cron jobs. **The second one is the clock of the world: each time it runs,
one turn passes.** Nothing in the game looks at the real date.

    */10 * * * *  python -m logistica mail      # answer the post
    0 6  * * *    python -m logistica turn      # one turn a day, at six

    0 */6 * * *   ...                           # or four turns a day
    0 6  * * 1    ...                           # or one a week

The two never run at once; if they meet, one waits. Every count in the game is
in turns: 60 without word loses a town, and after 90 without orders the server
stops writing to a warlord. Set a pace your players can keep up with.

`status` and `chronicle` show the umpire what is really going on.
A turn is one database transaction: it happens completely or not at all.

## Players

People can register themselves by emailing `JOIN`, or you can do it:

    python -m logistica player add MORGAN --email m@example.org --near PRAGUE
    python -m logistica player add MORGAN --disk morgan.d64

The first emails the codebook and first satchel. The second needs no email at all:
it makes a game disk with the first satchel already on it, and prints the codebook
for you to hand over. `player list`, `show`, `codebook`, `rekey`, `email` and
`remove` do the rest. Run `python -m logistica --help` for all of them.

`remove` ends that warlord's game for good. `rekey` is for a codebook that got out;
typing the new one into the C64 keeps the campaign.

### Playtesting

    python -m logistica newworld --playtest PRAGUE
    python -m logistica playtest on PRAGUE          # or for a world you already have
    python -m logistica playtest off

While it is on, every new player starts 3 to 6 marches from another one, with a road
between them, and the whole group stays as tight as the towns allow. The first
starts near the town you name; `NEAR` from anyone after that is ignored. Each
newcomer is told the name of his nearest rival, the town, and roughly which way it
lies. Players already seated do not move. The spacing is `PLAYTEST_APART` in
`rules.py`. Turn it off before a real game.

## Payloads

Every turn packs one payload for each player: everything that reached him that
day, coded so only his machine can read it. It is emailed if he has an address.
Give `turn` a folder and it writes each one there as well:

    python -m logistica turn --payloads /srv/logistica/payloads

    /srv/logistica/payloads/turn-00078/0001-MORGAN.txt

That file is the C64's `INBOX`, letter for letter. Every payload is also kept in
the database, so nothing is ever lost:

    python -m logistica player payload MORGAN                    # the last one
    python -m logistica player payload MORGAN --since 90 --send  # mail them again
    python -m logistica player payload MORGAN --all --disk new.d64

The last line is how you rescue somebody whose disk died: a fresh game disk, his
old codebook, and the whole war so far.

A player who sends no orders for 90 turns is no longer sent anything until he does.

## Playing

Put `build/logistica.d64` in drive 8, `LOAD"LOGISTICA",8` and `RUN` it.
To get a codebook, email the server:

    JOIN MORGAN NEAR PRAGUE

Moving mail between the C64 and email is up to you, in rising order of comfort:

1. Type it. Every line has two check letters.
2. `tools/postman.py DISK outbox` and `inbox` copy it to and from a disk image or
   an emulator's drive folder, to paste into any mail program.
3. `tools/postman.py DISK sync` sends and fetches it by itself.

## Building

`make` builds the disk; it needs cc65. `make test` needs an empty scratch
database named in `LOGISTICA_TEST_DB`, and wipes it. `tools/mapmaker.py`
redraws the world from source data; its header says from where.
It also draws `docs/umpire-map.png`, the world as the server sees it. **Never show a
player.** Git ignores that file, to keep it out of the repository.

## World data

Guns per head: Small Arms Survey, *Civilian Firearms Holdings, 2017*, in
`data/guns.csv`, scaled by `OLD_WORLD_LEFT` in `rules.py`. The six makes follow
continents and are invented.

Towns, lakes and wetlands: Natural Earth (public domain). Relief: ETOPO, NOAA
(public domain). Climate: Koeppen-Geiger map by Rubel, Brugger, Haslinger and
Auer, doi:10.1127/metz/2016/0816, through kgcpy (BSD).
