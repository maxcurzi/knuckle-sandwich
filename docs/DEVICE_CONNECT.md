# Letting an AI agent find and move the joint (Device Connect, part of the Model Hardware Standard)

The Model Hardware Standard (Anthropic, Arm, HHMI Janelia) is in research preview: you have to apply for access, and an open-source release is planned but has no date. Arm's
contribution, Device Connect, is open source (Apache 2.0) and is what `knuckle/recipes/joint/bridge.py` uses. When the full standard opens, only this adapter should
have to change.

```
uv run python -m knuckle.recipes.joint.ctrl.virtual_joint --plant fixtures/plant.json --tcp 7700   # simulated joint
uv run python -m knuckle.recipes.joint.bridge --joint 127.0.0.1:7700                               # or --joint /dev/ttyACM0
```

Agent side: Arm's MCP server in its own environment, with `fastmcp` below 4 (version 0.2.5 crashes with fastmcp 4):

```
uvx --from "device-connect-agent-tools[mcp]==0.2.5" --with "fastmcp<4" python -m device_connect_agent_tools.mcp
env: MESSAGING_BACKEND=zenoh ZENOH_CONNECT=tcp/127.0.0.1:7447 MESSAGING_URLS=tcp/127.0.0.1:7447
     DEVICE_CONNECT_DISCOVERY_MODE=d2d DEVICE_CONNECT_ALLOW_INSECURE=true
```

`ALLOW_INSECURE` turns off authentication. That is acceptable only because the bridge listens on 127.0.0.1. Before a robot is reachable over a network,
set up certificates and per-device access rules (Device Connect supports both).

Commands: `get_state`, `move_to` (within 150 degrees and 180 degrees/s), `stop`, and `arm` for a simulated joint only. Use this layer for commands such as
"go there" and do not try to balance through it: the fast control loop stays in the joint.

Tested 2026-12-23 on the simulated joint only: an isolated Claude, given no description of the device, found it, waved it twice and switched it off in
20 s. Never tried on real hardware.
