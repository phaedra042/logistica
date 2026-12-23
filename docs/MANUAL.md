# The warlord's manual

## What you know

You have a town, a name, and what old people remember: three towns that lie
*somewhere west* or *somewhere north*. There is no map in the machine and there
never will be. Get graph paper. Put your seat in the middle.

One square is one **march**: a day's walk on open ground, about 30 km. Reports
give bearings in marches. Eight compass points, whole marches, honest men doing
their best, so expect to redraw things. It is the real Earth, a long time after.

## The rule

A person walks one march a day with two days' food on his back. That is what a march **is**.
So one man, provisioned like that, can go one day out and one day back.
Everything past that is logistics.

* You can give him more. A back bears up to 10 days' food, but every day's food
  past two takes a twentieth off his pace. He speeds up as he eats it.
  `TAKE 6 DAYS FOOD` loads that much on each of them.

* Out of food, he spends days foraging. Good farmland feeds him more often than
  not. Desert does not. Hungry men walk at half pace, and then they die.
* He refills at your towns and your depots. Strangers feed a lone traveller
  about three times in five.
* A dead messenger sends no report. If someone is overdue, that is all you know.

Forest, hills and marsh take half as long again or twice as long; mountains
two and a half times. A handcart holds 40 rations and slows the party to seven
tenths. Horses double the pace. Armies starve faster than they fight.

## Orders

Press `O`, then `N`, and write a slip, one step on each line:

    GO TO PRAGUE
    HEAD EAST
    6 DAYS
    RETURN
    DONE

| step | what they do |
|---|---|
| `GO TO` place | walk to anywhere you have heard of. If nobody has been there and it is more than 8 marches off, they will not know the way |
| `HEAD` direction, `n DAYS` | walk by the compass for that many **days**, hungry ones included. Water stops them |
| `WAIT n` | stay put, watch |
| `DROP n` | bury rations as a depot, or unload them at your own town. No number: everything they can spare |
| `TALK`, `GIVE n` | ask a free town to join you, with a gift or without. Hungry towns are cheaper |
| `STORM` | take the place. Win and they stay as its garrison |
| `RAID` | take its food and scrap and keep walking |
| `HOLD n` | hold the road against everyone. At your own town, join its guard for good |
| `DIG n` | dig for scrap. Best on glass, where it also kills people |
| `SETTLE` name | found a town. Needs 40 people and empty ground |
| `BOARD` | take over a ship lying where they stand |
| `ARM` | hand all their guns and rounds to a town of yours |
| `RETURN` | come home. They do this anyway at the end of a slip |

Who goes: `TAKE 20 MEN 10 ARMS 5 CARTS 200 FOOD`, `TAKE HORSES`, `TAKE BOAT`,
`TAKE SHIP`, `TAKE 10 GUNS 500 ROUNDS`. With nothing said, it is one man on foot.

Other slips:

* `FROM BRNO` sends people from another town of yours.
* `WORK 6 2 1 1` sets a town's hands, in tenths, to fields, scrap, arms, walls.
* `BAND 12`, then steps, gives new orders to people already out.
* `LEAD`, on any slip from your seat, means you go with them.
* `TELL ALL` sends a man to every town and band to say where you are.
* `UNDO`, `CLEAR`, `NAMES` and `HELP` do what they say.

**Orders for your seat are obeyed the day the server reads them. Orders for
anywhere else have to be walked there**, by one man with two days' food, and
the answer walks back. `PACK 6` gives that man six days' food instead (nine at
most). `RIDER` puts him on a horse, if you have one.

One slip can lay a road:

    TAKE 20 MEN 10 CARTS 400 FOOD
    HEAD SOUTH 2 DAYS
    DROP 100
    HEAD SOUTH 2 DAYS
    DROP 100
    RETURN

When you are done, `S` seals the slips and writes them on your disk as `OUTBOX`.
Email the disk to the server.

## Letters

You can write to another warlord. Send someone to any town of his:

    WRITE TO BRNO
    SAY BROTHER, THE WINTER IS LONG.
    SAY SEND BREAD AND I WILL SEND IRON.

`WRITE TO` is short for going there, handing it over and coming home. Add `SAY`
lines until the paper is full, at 160 letters. Your man leaves it with the town,
and its steward sends it on to wherever he thinks his warlord is.

So a letter is two walks, and the answer is two more. Your man may never arrive,
or arrive and never get back to say so. Hostile bands read what they take. The
one mercy is that whoever gets your letter also learns the road it came by, and
can write back.

## Trade

Two warlords can strike a bargain, once or as a standing route:

    GO TO BRNO
    OFFER 500 EUROPEAN ROUNDS
    FOR 200 FOOD
    EVERY 30 DAYS
    RETURN

You can offer food, scrap, arms, guns and rounds. Leave out `EVERY` to trade once.
Add `SAY` lines if you want to explain yourself. The offer is made from the town
the slip leaves from, and gets a number.

He agrees with `ACCEPT 3`. That is a letter too: nothing moves until it reaches
your town. Then your steward loads carts and sends them, on time, without being
told again. They hand over the goods, load what is owed and walk home.

* The caravans are yours: your people, your carts, your food on the road.
* A caravan is as easy to rob as anyone. You will know only that it did not come
  back. The steward sends another; after three lost in a row he stops.
* No steward trades away his last fifteen days of food. Then you get less.
* `END 3` stops it, from either side, once word gets to the right town.

## Guns

Nobody can make a gun or a cartridge any more. Every town has a fifth of what its
people would own today, so America is flush and Japan has next to nothing. Digging
on glass finds more, wherever there used to be many.

A gunman is worth nearly three men with spears, and every fight costs him 20
rounds. He carries 40. Beyond that a cart holds 2,000 rounds, or 10 spare guns,
or 40 rations, and you choose.

**Rounds fit only guns of their own make.** There are six: American, Latin,
European, African, Asian, Pacific. Say which if you have several:
`TAKE 10 AMERICAN GUNS 500 AMERICAN ROUNDS`. One make to a slip. Say nothing and
the steward hands out whichever he has most use of.

## Ships

`TAKE BOAT` means a raft. Anybody can build one in three days. It keeps to the
shore and will cross a strait, never a sea.

There are 40 real ships in the world and there will never be more. If one lies in
your harbour, `TAKE SHIP`. She holds 150 people and 60 carts, and 60 days' food if
she sails from your own port. She stays where you land. Leave someone with her.

## Moving

Put `LEAD` on a slip and you go too. While you are on the road:

* You see what the band sees, the same day.
* `BAND 12`, with its own number, gives it new orders at once. Any other order
  needs a messenger, and he comes out of the men around you.
* If the band dies, so do you.

End the slip in a town of yours (`GO TO` it, and no `RETURN`), or `STORM` or
`SETTLE` one, and it is your seat. Your old steward knows where you said you were
going and sends messengers after you. **Nobody else knows you have moved.** They
go on writing to the old place until somebody tells them. `TELL ALL` does it.
If a messenger cannot find you, his satchel waits where he gave up.

## Reports

Your reports arrive on a disk of their own. Press `F`, put it in when you are
asked, then put your own disk back. Your campaign lives on your own disk.

Everything a party saw, leg by leg, arrives together when they get home. Big
parties spare a runner for news that will not wait. What you read is as old as
the walk back. The names list says when each thing was last *seen*, not what is
true.

## Keeping what you have

* Everyone eats a ration a day. Fields give several times more in summer than in
  winter, and south of the equator the year runs the other way.
* A town that hears nothing from you for 30 days starts to ask if you are dead.
  At 60 it stops being yours. Any messenger who calls resets the count.
* Raiders come for food. Walls and guards help.
* If your seat falls you run to your nearest town. If there is none, it is over,
  and you may `JOIN` again.

## Ambition

Press `A`. Declare one thing at a time:

* **Bread**: feed this many souls, with twenty days in store.
* **Crown**: hold this many places.
* **Road**: one man reaches a far city, by its old name, and comes home alive.
* **Throne**: rule a named city.

Renown is what it is all for, and distance is what earns it. Giving up an
ambition costs 20.
