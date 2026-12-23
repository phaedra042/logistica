-- Copyright (C) 2026 phaedra042
-- SPDX-License-Identifier: GPL-3.0-or-later
-- One day of life in every town on Earth, in one statement.
WITH c AS (
  SELECT p.id, p.pop, p.food, p.scrap, p.guard, p.ruin, p.works, p.walls,
         p.pop * 0.6 AS hands, p.pop + p.guard AS need, t.farm, t.wild,
         p.work_farm / 10.0 AS wf, p.work_scav / 10.0 AS ws, p.work_craft / 10.0 AS wc, p.work_build / 10.0 AS wb,
         greatest(0.15, 1 + least(0.85, abs(c.lat) / 60.0) * sign(c.lat)
                          * sin(2 * pi() * (%(day)s - 80) / 360.0)) AS season
    FROM place p JOIN cell c USING (id) JOIN terrain t ON t.id = c.terrain
), d AS (
  SELECT *, hands * wf * farm * 0.9 * season + least(pop, 160) * 0.5 * wild * greatest(0.45, season)
            + CASE WHEN ruin > 0 THEN hands * ws * 0.3 ELSE 0 END AS made,
         least(ruin, hands * ws * 0.03) AS dug,
         least(hands * wc * 0.02, scrap / 2) AS forged
    FROM c
), e AS (
  SELECT *, food + made - need AS rest, works + hands * wb AS done FROM d
)
UPDATE place p SET
  food  = CASE WHEN rest <= 0 THEN 0 WHEN rest > need * 150 THEN rest - (rest - need * 150) * 0.03 ELSE rest END,
  pop   = CASE WHEN rest < 0 THEN greatest(0, e.pop + rest / greatest(need, 1) * 0.04 * e.pop)
               WHEN rest > need * 30 AND e.pop < 1500 THEN e.pop * 1.0004 ELSE e.pop END,
  hungry = CASE WHEN rest < 0 THEN p.hungry + 1 ELSE 0 END,
  ruin  = e.ruin - dug,
  arms  = p.arms + forged,
  scrap = e.scrap + dug - 2 * forged
          - CASE WHEN done >= 1500 * (e.walls + 1) AND e.walls < 9 AND e.scrap - 2 * forged >= 10 * (e.walls + 1)
                 THEN 10 * (e.walls + 1) ELSE 0 END,
  walls = e.walls + CASE WHEN done >= 1500 * (e.walls + 1) AND e.walls < 9 AND e.scrap - 2 * forged >= 10 * (e.walls + 1)
                 THEN 1 ELSE 0 END,
  works = CASE WHEN done >= 1500 * (e.walls + 1) AND e.walls < 9 AND e.scrap - 2 * forged >= 10 * (e.walls + 1)
                 THEN 0 ELSE least(done, 1500 * (e.walls + 1)) END
FROM e WHERE p.id = e.id
