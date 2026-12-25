# KnuckleSandwich

**One prompt in, one buildable robot joint out.** Motor choice, gears, printable parts, a printed circuit carrier with
channels for the wires, firmware, simulation, control, a learned policy, print files, shopping list and assembly guide.

![Exploded view of the Knuckle One joint](docs/media/exploded.jpg)

> **Status: nothing here has run on real hardware yet.** Everything below is computed or simulated. The first joint has not
> been printed. If you build it, you are the test bench.

The brief for the joint in the pictures:

> A compact 3 Nm joint for a bench-top robot leg that I can print on an X1C and solder at home. 24 V, CAN bus, a 200 mm arm
> carrying 300 g, and it has to know its true output angle.

<!-- numbers:begin -->
| Knuckle One | Computed |
|---|---|
| Peak and continuous torque | 3.8 Nm and 1.28 Nm |
| Speed | 33 rad/s |
| Reduction | 7:1 herringbone planetary, printed |
| Size and mass | 90 x 98.6 mm, 649 g |
| Play at the output | 0.66 degrees |
| Parts to buy | about 168 GBP |
| Print time | about 17 h |
<!-- numbers:end -->

| | |
|---|---|
| ![Closed joint](docs/media/joint.jpg) | ![Planetary gears](docs/media/gears.jpg) |
| ![Circuit carrier](docs/media/carrier.jpg) | ![Wiring sheet](docs/media/wiring.jpg) |

The circuit board is 3D printed too: KiCad and Freerouting route it like any board, then the tracks become channels that
hold ordinary wire. No etching, no board house.

## How it works

```
size → layout → electronics → carrier → mechanics → plant → control → learn → firmware → stress → print → bom → guide → pack
```

- **An agent designs, the methods are its tools.** Search, equations, classical control and reinforcement learning are used
  where each fits.
- **The judge is hard to cheat.** Every claim is a check with a value, a limit, a method and a confidence. A failing check
  is shown as failing, and nobody may loosen the limit to make it pass.
- **One set of parameters** feeds the Rust simulator, MuJoCo, OpenModelica, the firmware and the browser.
- **Pair engineering.** Comment on a gear, a wire, a chart or a requirement. The agent answers with an explanation, a study
  or a redesigned variant next to the current one. Only the engineer accepts.
- **It is going to break, so repair is part of the design.**

Next to it, `robots/little` is the start of a small walking humanoid, under 50 cm tall.

[`robots/dentist`](robots/dentist/) is a design on paper for a small robot that pulls dandelions out of a lawn with a corkscrew
and carries them away: 3D model and print files, the driving program, safety rules, and simulations of the pull, the bin and whole days on a lawn.
Nothing of it has been built yet. The studio shows it too.

## Try it

You need [uv](https://docs.astral.sh/uv/), Rust, Node, KiCad 9, CalculiX, PlatformIO and, for print files, Bambu Studio.
This was built on one Linux workstation and has not been tried on a clean machine: `knuckle doctor` tells you what is missing.

```sh
uv sync
uv run knuckle doctor
uv run knuckle build knuckle-one   # a few minutes, results in build/knuckle-one/
uv run knuckle open                # the studio in your browser
```

## Read more

- [Architecture and rules](docs/ARCHITECTURE.md)
- [Open items](docs/INTEGRATION.md)
- [Tool benchmarks](bench/), measured before anything was chosen
- [Letting an agent find and move the joint](docs/DEVICE_CONNECT.md)

## Contributing

Run `sh tools/guard/install.sh` once. It turns on git hooks that block secrets and personal details before a commit or a push.

## Licence

[WTFPL version 2](LICENSE): do what the fuck you want to. Copyright 2026 Max Curzi.

**No warranty, of any kind.** This is a motor, a 24 V supply and printed gears, designed by software and never tested on
hardware. It can pinch, burn, break or catch fire. If you build it, you do so at your own risk, and nobody here is liable for
what happens.

Files from other people keep their own licences: the fonts in `studio/src/skins/fonts` (SIL Open Font License or Apache 2.0,
texts next to them), and the libraries that uv, Cargo, npm and PlatformIO download.
