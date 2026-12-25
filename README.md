# KnuckleSandwich

You describe a robot joint in a sentence or two, and KnuckleSandwich designs it: motor, gears, printable parts, a printed
circuit carrier with channels for the wires, firmware, simulation, control, a learned policy, print files, a shopping list and
an assembly guide. You look at the result in the studio, a web page where you can take the joint apart and comment on any part.

![Exploded view of the Knuckle One joint](docs/media/exploded.jpg)

> **Nothing here has run on real hardware yet.** Every number below is computed or simulated, and the first joint has not been
> printed. If you build one, you will be the first to test it.

The joint in the pictures was designed from this brief:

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

The circuit board is 3D printed as well. KiCad and Freerouting route it like any other board, and the tracks then become
channels that hold ordinary wire.

## How it works

```
size → layout → electronics → carrier → mechanics → plant → control → learn → firmware → stress → print → bom → guide → pack
```

These are the steps a design goes through. An agent runs them, and picks search, equations, classical control or reinforcement
learning for each problem.

Every claim about a design is stored as a check with a value, a limit, a method and a confidence. A check that fails is shown as
failing, and nobody may loosen its limit to make it pass. The Rust simulator, MuJoCo, OpenModelica, the firmware and the browser
all read the same set of parameters.

In the studio you can comment on a gear, a wire, a chart or a requirement. The agent answers with an explanation, a study or a
new variant that you can compare with the current one. Only you can accept a variant. Each design also comes with a repair plan.

## Robots

[`robots/dentist`](robots/dentist/) is a small robot that pulls dandelions out of a lawn with a corkscrew and carries them away.
The folder has the 3D model, print files, the driving program, safety rules, and simulations of the pull, the bin and whole days
on a lawn. None of it has been built. You can open it in the studio.

`robots/little` is the start of a small walking humanoid, under 50 cm tall.

## Try it

You need [uv](https://docs.astral.sh/uv/), Rust, Node, KiCad 9, CalculiX, PlatformIO and, for print files, Bambu Studio.
It was made on one Linux workstation and has not been tried on a clean machine. `knuckle doctor` lists what is missing.

```sh
uv sync
uv run knuckle doctor
uv run knuckle build knuckle-one   # a few minutes, results in build/knuckle-one/
uv run knuckle open                # the studio in your browser
```

## Read more

- [Architecture and rules](docs/ARCHITECTURE.md)
- [Open items](docs/INTEGRATION.md)
- [Tool benchmarks](bench/) behind the choice of CAD kernel, stress solver, simulators and the rest
- [Letting an agent find and move the joint](docs/DEVICE_CONNECT.md)

## Contributing

Run `sh tools/guard/install.sh` once. It turns on git hooks that block secrets and personal details before a commit or a push.

## Licence

[WTFPL version 2](LICENSE): do what the fuck you want to. Copyright 2026 Max Curzi.

**There is no warranty of any kind.** This is a motor, a 24 V supply and printed gears, designed by software and never tested on
hardware. It can pinch, burn, break or catch fire. If you build it, you do so at your own risk, and nobody here is liable for
what happens.

Files from other people keep their own licences: the fonts in `studio/src/skins/fonts` (SIL Open Font License or Apache 2.0,
texts next to them), and the libraries that uv, Cargo, npm and PlatformIO download.
