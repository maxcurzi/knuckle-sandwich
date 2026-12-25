"""The swappable tool. A tool is a tower that slides into the chassis, with one plug.

A resistor in the plug says which tool it is. The motor controller reads it, and the interlocks keep every motor off when
no known tool answers, so a half-plugged or strange tool never gets power. To add a tool: give it a resistor and a class
with the same small interface as pull.Pull, and write its own rules into safety.py first. The corkscrew's rules are of no
use to a tool that works in another way.
"""
from .pull import Pull

TOOLS = {"corkscrew": (10.0, Pull)}     # name: (kilo-ohms in its plug, class that runs one treatment)
SPREAD = 0.1                            # share by which a reading may differ


def name_of(kohm):
    """Which tool sits in the robot, "" for none or an unknown one."""
    for name, (own, _) in TOOLS.items():
        if abs(kohm - own) <= SPREAD * own:
            return name
    return ""


def treatment(name, cfg):
    """A new treatment of one weed. It has step(senses) -> Command, result ("" until it ends) and packed."""
    return TOOLS[name][1](cfg)
