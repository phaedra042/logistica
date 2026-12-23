-- Copyright (C) 2026 phaedra042
-- SPDX-License-Identifier: GPL-3.0-or-later
-- LOGISTICA ULTIMA: the state of the world. All of it.
CREATE TABLE meta (k text PRIMARY KEY, v text NOT NULL);

CREATE TABLE terrain (
  id smallint PRIMARY KEY, name text, cost real, farm real, wild real, forage real, hazard real);

CREATE TABLE cell (                      -- land only; a missing id is water
  id int PRIMARY KEY, terrain smallint NOT NULL REFERENCES terrain, landmass int NOT NULL,
  lat real NOT NULL, lon real NOT NULL);

CREATE TABLE ruin (cell int PRIMARY KEY REFERENCES cell, name text NOT NULL, per100 real NOT NULL, make int NOT NULL);   -- what the glass was called

CREATE TABLE warlord (
  id int PRIMARY KEY GENERATED ALWAYS AS IDENTITY,
  name text NOT NULL, email text,       -- no email: the umpire hands him his payloads
  key bytea NOT NULL, seat int,
  joined int NOT NULL, last_order_day int NOT NULL,
  party int,                             -- not null: he is on the road with this party, and seat is where he left
  rally int,                             -- where he said he could be found
  confirmed boolean NOT NULL DEFAULT false, alive boolean NOT NULL DEFAULT true,
  renown int NOT NULL DEFAULT 0, last_seq int NOT NULL DEFAULT 0, serial int NOT NULL DEFAULT 0,
  amb_kind smallint NOT NULL DEFAULT 0, amb_n int NOT NULL DEFAULT 0,
  amb_cell int, amb_prize int NOT NULL DEFAULT 0, amb_day int NOT NULL DEFAULT 0);
CREATE UNIQUE INDEX one_living_warlord_per_address ON warlord (lower(email)) WHERE alive;

CREATE TABLE place (
  id int PRIMARY KEY REFERENCES cell, name text NOT NULL, kind text NOT NULL,   -- town, camp
  owner int REFERENCES warlord,
  pop double precision NOT NULL, food double precision NOT NULL, scrap double precision NOT NULL DEFAULT 0, arms double precision NOT NULL DEFAULT 0,
  horses int NOT NULL DEFAULT 0, walls int NOT NULL DEFAULT 0, guard int NOT NULL DEFAULT 0,
  ruin double precision NOT NULL DEFAULT 0, works double precision NOT NULL DEFAULT 0,
  work_farm int NOT NULL DEFAULT 8, work_scav int NOT NULL DEFAULT 1,
  work_craft int NOT NULL DEFAULT 0, work_build int NOT NULL DEFAULT 1,
  gear jsonb NOT NULL DEFAULT '{}',      -- {make: [guns, rounds]}
  per100 real NOT NULL DEFAULT 0, make int NOT NULL DEFAULT 1,
  belief int,                            -- where the steward THINKS the warlord is
  last_word int NOT NULL DEFAULT 0, hungry int NOT NULL DEFAULT 0,
  CHECK (work_farm + work_scav + work_craft + work_build = 10),
  CHECK (pop >= 0 AND food >= 0 AND scrap >= 0 AND arms >= 0 AND horses >= 0 AND guard >= 0));
CREATE INDEX ON place (owner);

CREATE TABLE depot (                     -- food buried by the road
  cell int REFERENCES cell, owner int REFERENCES warlord, food double precision NOT NULL CHECK (food >= 0),
  PRIMARY KEY (cell, owner));

CREATE TABLE party (                     -- everyone on the road
  id int PRIMARY KEY GENERATED ALWAYS AS IDENTITY,
  owner int REFERENCES warlord,          -- null: raiders
  num int NOT NULL DEFAULT 0,            -- the number the warlord knows them by
  kind text NOT NULL,                    -- courier, band, raiders
  plan jsonb NOT NULL DEFAULT '[]', pc int NOT NULL DEFAULT 0,   -- the order slip, and how far down it they are
  men int NOT NULL, arms int NOT NULL DEFAULT 0, carts int NOT NULL DEFAULT 0,
  food double precision NOT NULL DEFAULT 0, scrap double precision NOT NULL DEFAULT 0, mounted boolean NOT NULL DEFAULT false,
  gear jsonb NOT NULL DEFAULT '{}',
  pack int NOT NULL DEFAULT 2,           -- days of food each back is told to carry
  boat int NOT NULL DEFAULT 0, ship int, -- 0 on foot, 1 may raft, 2 has a ship
  belief int, hops int NOT NULL DEFAULT 0,
  origin int NOT NULL, cell int NOT NULL, target int NOT NULL, target_party int,
  path int[] NOT NULL, step int NOT NULL DEFAULT 0, progress double precision NOT NULL DEFAULT 0,
  leg text NOT NULL DEFAULT 'out',       -- out, hold, back
  leg_from int NOT NULL DEFAULT 0,       -- day this leg began
  hunger int NOT NULL DEFAULT 0, until_day int NOT NULL DEFAULT 0,
  orders jsonb, letter text,
  route int, goods jsonb,                -- a trade caravan, and what is on its carts
  halted text,                           -- why this leg will end early
  sent int NOT NULL, due int NOT NULL);
CREATE INDEX ON party (cell);

CREATE TABLE ship (id int PRIMARY KEY, name text NOT NULL, cell int NOT NULL, crew int);
CREATE INDEX ON ship (cell);

CREATE TABLE route (                     -- a bargain between two warlords, walked by a's people
  id int PRIMARY KEY GENERATED ALWAYS AS IDENTITY,
  a int NOT NULL REFERENCES warlord, a_town int NOT NULL, b int NOT NULL REFERENCES warlord, b_town int NOT NULL,
  give int NOT NULL, give_make int NOT NULL, give_n int NOT NULL,
  want int NOT NULL, want_make int NOT NULL, want_n int NOT NULL,
  every int NOT NULL,                    -- days between caravans; 0 = just once
  open boolean NOT NULL DEFAULT false,   -- a's steward is sending
  willing boolean NOT NULL DEFAULT false, -- b's steward is receiving
  next_day int NOT NULL DEFAULT 0, party int, due int NOT NULL DEFAULT 0, lost int NOT NULL DEFAULT 0);

CREATE TABLE report (                    -- knowledge, and whose satchel it is in
  id int PRIMARY KEY GENERATED ALWAYS AS IDENTITY,
  warlord int NOT NULL REFERENCES warlord, seen int NOT NULL,
  carrier int REFERENCES party ON DELETE SET NULL,
  text text NOT NULL DEFAULT '', marks jsonb NOT NULL DEFAULT '[]',
  at int,                                -- or lying unread in a town, waiting for him
  delivered int, mailed boolean NOT NULL DEFAULT false);
CREATE INDEX ON report (carrier);
CREATE INDEX ON report (warlord) WHERE delivered IS NOT NULL AND NOT mailed;

CREATE TABLE known (                     -- each warlord's private numbering of the places he has heard of.
  warlord int NOT NULL REFERENCES warlord, h int NOT NULL,     -- the client only ever sees h
  cell int NOT NULL, name text NOT NULL,
  seen boolean NOT NULL DEFAULT false,   -- someone of his has stood there and got home
  ours boolean NOT NULL DEFAULT false, PRIMARY KEY (warlord, h), UNIQUE (warlord, cell));

CREATE TABLE expected (                  -- who the clerk is watching the road for; built ONLY from what was
  warlord int NOT NULL REFERENCES warlord, num int NOT NULL,   -- delivered, so it can never betray a death
  due int NOT NULL, cell int NOT NULL, name text NOT NULL, PRIMARY KEY (warlord, num));

CREATE TABLE payload (                   -- every satchel ever packed, unsealed, so it can be sealed again
  warlord int NOT NULL REFERENCES warlord, serial int NOT NULL, day int NOT NULL, plain bytea NOT NULL,
  PRIMARY KEY (warlord, serial));
CREATE INDEX ON payload (day);

CREATE TABLE orders (
  id int PRIMARY KEY GENERATED ALWAYS AS IDENTITY,
  warlord int NOT NULL REFERENCES warlord, seq int NOT NULL, received timestamptz NOT NULL DEFAULT now(),
  body jsonb NOT NULL, done_day int, UNIQUE (warlord, seq));

CREATE TABLE inbox (message_id text PRIMARY KEY, received timestamptz NOT NULL DEFAULT now(), outcome text);
CREATE TABLE outbox (
  id int PRIMARY KEY GENERATED ALWAYS AS IDENTITY, to_addr text NOT NULL, subject text NOT NULL,
  body text NOT NULL,
  disk jsonb,                            -- {warlord, first, last, starter}: the .d64 to make and attach when it goes
  created timestamptz NOT NULL DEFAULT now(), sent timestamptz);

CREATE TABLE chronicle (                 -- the umpire's eyes only
  id int PRIMARY KEY GENERATED ALWAYS AS IDENTITY, day int NOT NULL, warlord int, text text NOT NULL);
