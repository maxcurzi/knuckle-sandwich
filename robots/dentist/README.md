# The Dentist

The Dentist is a small robot that pulls dandelions out of a lawn, with the top 7 cm of their roots. It drives on its own and finds
the rosettes with a camera. It winds a corkscrew 73 mm into the ground around each one, lifts the plug out and drops it into its
bin. After four weeds it empties the bin on a mat at the edge of the lawn. If a weed falls off on the way, the robot looks for it.
A weed that it can't pick up again goes on a list for you.

| | |
|---|---|
| ![The robot, with its antenna on a dandelion stalk](media/robot.jpg) | ![One pull in four steps, cut open](media/one_pull.jpg) |

> **Nothing here has been built, and no part of it has touched a lawn.** Every number below is calculated or simulated. The soil numbers are good to about a factor of two. The program that recognises dandelions in a picture and
> the program that reads the sensors and drives the motors are not written yet. Have someone qualified check the design
> before you build or run it.

You can try it in the studio of this repository, where you change the soil, the slope, the battery's age or the camera's error and see
which part reaches its limit first:

```sh
uv run python robots/dentist/studio.py && uv run knuckle open      # then pick "The Dentist" at the top right
```

## Size, speed and price

| | |
|---|---|
| Size | 250 x 212 x 227 mm. The antenna on its stalk reaches 500 mm above the grass |
| Weight | 2.71 kg with an empty bin, 3.36 kg full |
| Run time | 3.0 h new, 2.4 h with an aged battery, 2.1 h aged at 5 °C. Aged, cold **and** in long grass: 1.9 h, which misses the 2 h goal |
| In two hours (simulated, 20 lawns) | typically 43 weeds pulled (17 to 68) and 114 m² looked at. With a camera that is 8 mm off instead of 5: 30 |
| A whole 240 m² lawn | 3.7 to 6.3 hours of work and 2 to 4 charges |
| Pulled at the first or second try | 90 % of the weeds it went for, 74 % with the worse camera |
| Fell off before the bin | 3 of 171 in the weed simulation. The camera then looks 13 cm around the hole, and the robot tries once more. On the 20 lawns, 19 of 829 weeds fell, 8 stayed lying there, and 6 of those were on the list |
| Bin emptied completely | 29 of 42 loads in simulation. In the others one or two weeds stayed in until the next load |
| Highest pressure on the lawn | 8 kPa on a young lawn, under a wheel. 18 to 21 kPa on a moist one, under the foot while it pulls. For comparison: 70 kg on one shoe of 200 cm² is 34 kPa |
| Parts | about £1,130 for the parts that have been priced, or £800 for a version that manages only young, soft lawns. **Some 25 things on top have no price yet**: small bearings, relay and MOSFET board, 5 V supply, sensors, buttons, plugs, screws, filament, a charger, having the battery welded and more. They are listed at the end of `budget/prices.toml`. So is the source of position corrections: a paid service, or a second receiver for about £300 |
| Machine shop | none. Every custom part is printed or cut by hand, see [below](#how-it-is-made) |

## What it will not do

- **Newly sown grass.** Wait 6 to 8 weeks, until the turf holds together. Before that the plug falls apart in the coil.
- **Dry or firm soil.** At about 20 kPa of shear strength the corkscrew's motor reaches its limit. In firmer soil, or facing downhill, the
  screw lifts the robot off its wheels instead of going in. When the screw gets no deeper, or the robot leans more than
  3 degrees or turns more than 4, the program stops, backs the screw out and moves on. Best is a day or two after rain. The 20 kPa hold only where the ground
  under the foot is level with the ground under the wheels to about 2 mm. Where it stands 3 mm higher, the limit is about 16.
- **Kill every weed the first time.** Dandelion roots go down 15 to 45 cm, and the screw takes the top 7 cm. Some come back. For
  dock, another weed with a taproot, one study found 73 % regrowth after cutting at 5 cm and 20 % at 10 cm. So the robot has to
  come round again every 2 to 8 weeks.
- **Work under trees or along walls.** It needs open sky for its position. The dock and the emptying spot must stand at least
  2 m from walls, hedges and trees.
- **Notice a position that drifts slowly.** It compares the satellites with its wheels, and stops at a jump or at a drift faster than about 10 cm/s.
  Below about 5 cm/s it follows the wrong position, even over the edge of the lawn. Nobody knows whether a receiver ever drifts like this, and no
  simulation here includes it. Stay near on the first days, and keep the robot away from ponds, steps and roads.
- **Pull on slippery wet grass.** In ordinary moist soil the screw then turns the robot, even on level ground, and the robot gives that
  weed up. It never pulls on more than 10 degrees of slope.

## How one pull works

1. **Foot down.** Between pulls the screw leans back over the bin, so it stands up first. Then a crank lowers a ring onto the grass.
   Four thin steel fins under it stop the robot from turning around its own screw. Three small flaps feel the ground, and the screw gets
   power only while all three are pressed.
2. **Screw in.** The coil is a shop-bought hand weeder without its handle. The robot's weight pushes in the first turn. After that
   the coil pulls itself down and presses the foot onto the lawn, so the robot can stay light.
3. **Lift.** At the bottom, the feed runs a little slower than the coil's pitch, which shears the plug loose. The lift then needs
   about a fifth less force than a straight pull from the same depth. A few quick turns shake soil back into the hole.
4. **Tip and push off.** In the last 11.5 mm of the lift, a slot tips the screw 55 degrees back over the bin. It turns
   backwards, a disc winds down the coil like a nut on a bolt, and pushes the weed off.
5. **Pack.** A paddle presses it against the back door. After four weeds the robot backs up to the next free place on the mat, the
   door unlocks and the paddle sweeps the bin out.

## How it is made

You print the custom parts or cut them by hand. The metal parts that carry load are bought.

- **3D printer.** The plates are laid out for a Bambu Lab X1C with its standard 0.4 mm hardened nozzle, and keep clear of the 18 x 28 mm
  corner in front on the left that it can't reach. Any printer with a bed of 250 x 250 mm that prints nylon with carbon fibre will do.
- **Three filaments:** 1.23 kg of PETG for most parts, 0.25 kg of TPU 95A for tyres, bumper and other soft parts, 0.21 kg of nylon with
  carbon fibre (PA6-CF) for everything that carries the load. The TPU doesn't go through Bambu's AMS, and the nylon must be dried first.
- **The shell** is one piece, 242 x 212 mm on the bed. It prints upside down without supports, in about 6 hours. All ten plates together
  take about 72 hours by a trial slicing in PrusaSlicer.
- **Measure before you print.** The shop states only the corkscrew's width, and the screw holes of the servos are taken from pictures. Buy those parts first,
  measure them, change the numbers in the CAD files, and only then print the plates that hold them. The shell can be printed at any time.
- **Hacksaw and file** for the corkscrew's handle, two lead screws and four fins from a steel strip.
- **Hand drill** for one hole, through the corkscrew's shank. A printed guide holds the drill straight.
- **Bought parts:** the corkscrew, bearings, lead screws and nuts, bolts, and a toothed aluminium sleeve that
  is glued into the corkscrew motor's gear, because the motor's teeth are too fine to print.

The strength checks of the printed parts take nylon that is soaked with water, at the most the motors may do, with a safety
factor of 1.5 already taken off. The tightest are the teeth of the corkscrew motor's gear and the leaf of the release disc, both at nearly all of the 43 MPa allowed.
For their sake the program limits this motor to 2.2 N·m, 4 % more than it needs in the firmest soil it is made for. Next come the groove that guides the corkscrew, at 15 of 17 if a
stone pushes its tip aside with 20 N, the foot crank's inner teeth at 30 of 36, and the bolt pressing on the inside of the screw's shaft at 25 of 36. The corkscrew hangs on two pins and is kept upright by two more in grooves, which
leaves its tip about 3 mm of play. Printed parts differ a lot from printer to printer, so load the
finished tower on a stand first, with 25 kg and at the screw's full torque, as the build steps say. The print files are in `cad/print/`, the step-by-step instructions in the 3D model.

## Dock, battery and tool

![The robot on its dock](media/dock.jpg)

The **dock** is a printed stand with two contacts: M5 screws that slide in their holes and are pushed out by springs. The satellite position is good to a centimetre or two, and the contacts
need 8 mm. So the camera steers the last 10 cm by a printed mark on the dock's plate. On all 20 simulated lawns the robot ended on the dock. Without the mark, one of 8 had to call for help, and another needed five more tries. If the voltage does not rise, it backs out and comes in
again, five times, then calls for help.

The **battery** is a drawer behind the red tongue in the robot's mouth. No tools: red button in, pull, push in the next one, red
button out, press the green one for a moment (0.2 to 3 seconds; it counts when you let go). Do this just in front of the dock, then push the robot back onto it before you press start. After a loss
of power it no longer knows which way it faces, so it starts nowhere else. `Pilot.remember()` gives everything that it must not forget: the lanes and weeds still to do, the load and the used places on the mat. The main
program on the robot, which is not written yet, has to save that after every change of state. If the power went in the middle of a pull, it asks you to
look at the screw first. It charges in the robot at the dock, or on its own through the same two metal strips. At the dock it stays about 40 minutes longer than
the voltage alone would ask for, until the battery is really full.

The **mat** is yours to lay out: weed-control fabric or a tarpaulin, 5.6 x 1.0 m, pegged flat along the edge of the lawn where the map says,
at least 2 m from trees and walls. It has 54 places for a bin load; the weediest simulated lawn needed 50. In front of it the robot needs
0.6 m of free lawn to turn. When the mat is full, the robot drives home and calls. Carry the heaps away before you press start, and take the mat up after the job.

The **tool** is a tower that lifts out with the screw and its lift. Take the battery, the antenna and the shell off,
pull one plug, turn the foot's crank to the back and undo six screws from below. The foot's ring comes off downwards. A resistor in the plug tells the robot which tool it has, and with an unknown one the motors stay off.
Only the corkscrew exists. To add another, see `autopilot/tools.py` and `[tool]` in `params.toml`, and write that tool's own
safety rules first.

## What can hurt you

The robot has a rule against each of these. Rules can fail, and none of these has been tested on a real machine.

- **Before a hand goes near the screw, the foot or the paddle, and before you lift the robot: red button in, battery out, gloves on.**
  When it calls for help, its motors are off, but only a program holds them off.
- **It starts moving by itself.** The lamps flash for 3 seconds after a press of the green button, before it leaves the dock, and whenever it has
  stood still for more than 10 seconds. Once it has set off, one press is good for the whole lawn: after each charge it goes on by itself, **also the
  next morning**. If somebody shoves it out of the dock, it drives back in, also at night. `go_on_after_charge = False` in `autopilot/config.py` makes it wait for a press every time. If it can't leave the dock within
  10 minutes of a press (too dark, battery not full, no position), it wants a new one.
- **The corkscrew.** It is a bare steel spiral under the robot. It turns only with the foot pressed on the ground, or tipped
  into the bin under the closed shell. A touch on the shell stops the screw, but not everything: the foot and the lift may still go
  up, and the wheels ease up to 5 cm away from the touch. Then it stands still until it knows again where it is. Lifting or tilting the robot stops all motors until
  somebody presses start.
- **The red button** cuts the motors' power directly, without any software, through one relay. If that relay ever sticks, only
  the software rules are left. A second switch in series, a MOSFET, opens when the safety controller's program hangs.
- **The lift.** It is strong enough to crush a finger: it pulls with hundreds of newtons. The program allows that only with the foot
  pressed on the ground and the screw's tip in the soil. Everywhere else, and after every stop until it has been at its top, it is held to about 70 N, 7 kg on a kitchen scale.
  It goes up again after 0.4 s without moving or as soon as somebody touches the robot, and after a stop it never pushes the screw down again. What pushes is the sharp end of a 6 mm wire:
  **at 70 N it can go through a hand.** The limit is a setting in the servo, and nobody has measured what the servo really does with it. Gears and slides can pinch as well.
- **The fins and the tip of the coil.** Sharp, even with the power off. Hold the robot by its sides, never with a hand under it.
- **Cables and pipes.** The screw goes 73 mm deep. Mark garden lighting, irrigation and robot-mower wires as no-go strips.
- **The battery.** Three lithium cells. Have the pack welded by a battery shop, and charge it where a fire could not spread.
- **Children and pets.** Do not let it run unattended with either on the lawn.
- **Water.** The electronics are not protected from rain.

## What is in here

| Folder | What it does |
|---|---|
| `params.toml` | the numbers that everything else reads |
| `autopilot/` | the driving program: map, search lanes, position, pulling, trouble, and the safety rules in `safety.py`. The simulations and the tests run this same code |
| `firmware/` | the safety rules again, in C++ for the motor controller, compared with the Python ones over 90,000 random steps |
| `pull/` | the robot against the soil: does it hold, tip or turn, and how hard does it press |
| `handover/` | weeds from the screw into the bin and out of it, in a physics simulation |
| `lastmile/` | the last 16 cm, when the weed is out of the camera's view |
| `mission/` | whole working days on made-up lawns with trees, pets, bad position signals and lookalike plants |
| `budget/` | weight, balance, torque, energy and prices, with every check that passes or fails |
| `analysis/` | 2,520 simulated pulls, one for every soil, slope, bump and grass that the studio lets you choose |
| `cad/` | the 3D model as text files, for the 3D Builds page on claude.ai; `robot.glb`, `motion.json` and `plates.json` are the same model for the studio; print files and the dock's mark in `cad/print/` |
| `studio.py` | hands all of it to the KnuckleSandwich studio |

```sh
uv run python robots/dentist/budget/budget.py     # every check with its limit
uv run python robots/dentist/pull/run.py          # two minutes
uv run python robots/dentist/handover/run.py      # half an hour
uv run python robots/dentist/mission/run.py       # 20 lawns, a few minutes; also --whole, --hard, --what-if
uv run python robots/dentist/analysis/pull_grid.py # 40 minutes
uv run pytest tests/test_dentist_*.py
```

## When it calls for help

When something is wrong and the program can't sort it out, the robot stops, switches the motors' supply off, says why, and waits for
somebody to press start.
**Before you put a hand near the screw, the foot or the paddle: red button in, battery out, gloves on.**

| It says | What happened, and what to do |
|---|---|
| position in doubt | The satellites and the wheels disagree, and nothing explains it. Carry it to the dock and press start there. Never move the base antenna during the season |
| no position, off the map, no way home, cannot get there, cannot dock | It can't see enough sky, or something stands in its way |
| wheels turn, but it stays; does not get on | A hole or a root, or something in its way. Lift it out |
| look at the screw | It was interrupted in the middle of a pull. Take the weed off and turn the disc back to the tip of the screw |
| lost its place, screw not at the top | It no longer knows how deep the screw is, because a servo was silent for a quarter of a second or somebody wound the lift, or the lift can't get up. Wind the lift by hand until the tip is out of the ground, turn the foot's crank until the foot is up, then wind the lift on **all the way to the top**, as the last steps of the 3D model's instructions say. With the foot down, the screw would meet the bin and the paddle on its way back |
| the mat is full | Carry the heaps away. It then brings out what is still in the bin |
| the bin does not get empty, askew on the mat, cannot back up to the mat | Look at the bin and the mat |
| the foot does not close, the screw does not stand up, pull stuck, paddle stuck | Something jams. Look for grass, soil or a stone, also in the slot that tips the screw |
| battery flat, does not charge, loose contact, servos silent, computer silent, sensors lost, unknown tool | Check the battery, the plugs and the dock |
| lifted, tilted, red button, touched all the time | The message names the cause |
| waiting for start, too dark, battery not full, touched | It could not leave the dock within 10 minutes of a press. Press again when that is over |
| stuck: and what it was doing | The program itself did not get on. Press start. If it happens again, it is a fault worth reporting |

**Never wind the lift part of the way.** Its servo tells the angle, but not whole turns, 8 mm each. If somebody winds it by whole turns while the
power is off and then stops halfway, the robot doesn't notice, and the leaning screw can scrape the paddle.

In 256 simulated runs, many of them with extra trouble added, it called 22 times: 11 times in doubt about its position, 6 times stuck in a hole or on a root, and
5 times at the dock. On the 20 ordinary lawns, and in 12 runs over a whole lawn, it never called. It left the lawn once, by 1 mm: with a hedge along the dock's side and a looser limit on the satellite signal than the one that is set.
After three places in a row that are too firm it drives home without calling, and tries again the next morning or when somebody presses start.

At the end of the job it hands you a list (`Pilot.left_over()`): weeds that lie on the lawn, that would not come out, or that it could not reach.
A plant that it missed twice also counts as "lying", because the camera can't tell the two apart.

## Checks that fail

`budget/budget.py` lists every check with its limit. These are the ones that miss it:

- **Weight and grip have little to spare.** The robot needs enough weight to push the screw in and enough grip not to be turned by it. The
  soil figures are only good to about a factor of two, so the budget asks for 1.5 times what is needed. In moist soil the robot's weight is 1.48 times the push the screw's first turn needs on
  level ground, but only 1.05 times when it faces 10 degrees downhill. Foot, fins and wheels hold 1.18 times the twist of the screw.
- **Ground 3 mm higher under the foot than under the wheels.** In moist soil the robot turns 8 degrees instead of the 4 it
  may, so it stops that pull and moves on.
- **Pressing the foot onto ground too hard for its fins** takes 0.37 N·m. The small servo gives 0.35 for a second or two. The robot
  then lifts the foot and gives that weed up.
- **Winding off a whole plug of moist soil that sticks with nearly all its strength** needs 1.5 N·m, and the program allows 1.35, to spare the release disc's leaf.
  The robot then rocks the screw back and forth, and calls for help if that does not work. Try this by hand first.
- **Two hours with an aged battery at 5 °C in long grass**: 1.9 h.

## Test these before you buy everything

1. The hand weeder in your own lawn: does the plug come out whole, and does a disc push it off the coil?
2. One screw servo and the lift on a wooden frame, screwed to the ground.
3. The camera on a stick: how far off is its idea of the crown's centre? The design needs 5 mm. The closest comparable student
   robot reports 8.3.
4. The current the electronics really draw. Between 40 and 50 % of the energy goes there, computer and camera included, and
   that number is an estimate. With twice as much, a new battery still lasts 2.1 h.

## Ways to unload a screw that did not work

These were tried in simulation, with weeds that bend and tangle.

| Idea | What happened |
|---|---|
| A soft comb that strips the weed onto a tray, and the tray tips into the bin | 0 of 48 weeds reached the bin |
| A bin that slides under the raised screw | weeds dropped in, but after about four it jammed and could not be emptied |
| A shovel that carries the weed over a fixed floor into the bin | lost weeds onto the lawn or jammed in nearly every run |
| The tipping screw over a bin whose floor drops open | filling worked, emptying failed in 5 of 6 runs: the weeds tangle and stay on the open floor |
| A lip on the paddle to hold the weeds back | straight and high enough to help, it hits the screw. Leaning back, it let only 1 of 183 weeds fall, but weeds hooked onto it: 20 of 46 loads kept some, against 13 of 42 without a lip |

## Sources

[Depth and regrowth of dock](https://kbe.fp.tul.cz/images/pdfka/vedecke%20publikace/nadobove%20experimenty/stoviky/Grassl.%20Sci.%20in%20Europ._Mechan.%20weeding%20of%20Rum.%20obtusifolius_Hujerova_2011.pdf) (which cites the 1993 study with the 73 and 20 %; its own trial found 37 % at 5 cm and 28 % at 20 cm) and
[dandelion roots](https://gardenorganic-assets.s3.eu-west-2.amazonaws.com/documents/taraxacum-spp.pdf). Prices, with dates and shops, are in
`budget/prices.toml`. What the simulated lawns assume is in `mission/assumptions.toml`, where guesses are marked.

The code and the design files are under the repository's [licence](../../LICENSE): do what you want, with no warranty of any kind.
