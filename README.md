# KnuckleSandwich

KnuckleSandwich is a general-purpose engineering design tool. The idea is that you describe what you want to build, and an agent
designs it from start to finish with open source engineering tools: calculations, simulations, 3D parts, electronics, firmware,
print files, a shopping list and build steps. You look at the result in the studio, a web page where you can take the design apart
and comment on anything in it.

![The studio, with a weeding robot on screen: nine checks fail, and the parts they concern glow red](docs/media/studio.jpg)

## Where it stands

**The automatic route only designs motorised joints so far.** Its requirements form, its 14 steps and the agent's instructions were
written for one. The engine, the checks, the comments, the variants and most of the studio don't depend on what is being
designed, and the weeding robot below uses the studio too, but its design was made by hand. Opening the automatic route to any kind of design is
the current work.

**Nothing here has run on real hardware yet.** Every number is computed or simulated, and none of the designs has been printed. If you
build one, you will be the first to test it.

## The tools it uses

| Job | Tools |
|---|---|
| 3D parts | build123d, manifold3d, trimesh, own code for gear teeth |
| Stress and heat | gmsh with CalculiX, own thermal models |
| Motion and control | MuJoCo, OpenModelica, python-control, an own simulator in Rust that also runs in the browser |
| Learning | own trainer in Rust |
| Electronics | KiCad, Freerouting, ngspice, an own board router as a second opinion |
| Firmware | PlatformIO, SimpleFOC, ESP32 |
| Printing | Bambu Studio |
| Agent | Claude Code with its own set of commands |

Each one was picked by trying it against others on the same task: 74 options were looked at and 52 of them were run. The results,
including the failures, are in [`bench/`](bench/). Where an existing tool did the job it is used as it is, and own code fills the gaps.

## How it works

A design goes through a chain of steps. A step runs again only when something it depends on has changed.

Every claim about a design is stored as a check with a value, a limit, a method and a confidence. A check that fails is shown as
failing, and nobody may loosen its limit to make it pass.

In the studio you can comment on a part, a wire, a chart or a requirement. The agent answers with an explanation, a study or a
new variant that you can compare with the current one. Only you can accept a variant.

## Example designs

### A motorised joint

It was designed automatically from this brief:

> A compact 3 Nm joint for a bench-top robot leg that I can print on an X1C and solder at home. 24 V, CAN bus, a 200 mm arm
> carrying 300 g, and it has to know its true output angle.

![Exploded view of the joint](docs/media/exploded.jpg)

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

### A weeding robot

![The weeding robot](robots/dentist/media/robot.jpg)

[`robots/dentist`](robots/dentist/) is a small robot that pulls dandelions out of a lawn with a corkscrew and carries them away.
The folder has the 3D model, print files, the driving program, safety rules, and simulations of the pull, the bin and whole days
on a lawn. You can open it in the studio.

### A small walking humanoid

`robots/little` is the start of a humanoid under 50 cm tall. Work on it has stopped.

## Try it

You need [uv](https://docs.astral.sh/uv/), Rust, Node, KiCad 9, CalculiX, PlatformIO and, for print files, Bambu Studio.
It was made on one Linux workstation and has not been tried on a clean machine. `knuckle doctor` lists what is missing.

```sh
uv sync
uv run knuckle doctor
uv run knuckle build knuckle-one   # the joint: a few minutes, results in build/knuckle-one/
uv run knuckle open                # the studio in your browser
```

## Read more

- [Architecture and rules](docs/ARCHITECTURE.md)
- [Open items](docs/INTEGRATION.md)
- [Tool benchmarks](bench/) behind the choice of tools
- [Letting an agent find and move the joint](docs/DEVICE_CONNECT.md)

## Contributing

Run `sh tools/guard/install.sh` once. It turns on git hooks that block secrets and personal details before a commit or a push.

## Licence

[WTFPL version 2](LICENSE): do what the fuck you want to. Copyright 2026 Max Curzi.

**There is no warranty of any kind.** The designs here have motors, batteries, 24 V supplies, sharp tools and printed gears. Software
designed them and nobody has tested them on hardware. They can pinch, cut, burn, break or catch fire. If you build one, you do so at
your own risk, and nobody here is liable for what happens.

Files from other people keep their own licences: the fonts in `studio/src/skins/fonts` (SIL Open Font License or Apache 2.0,
texts next to them), and the libraries that uv, Cargo, npm and PlatformIO download.
