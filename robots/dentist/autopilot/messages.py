"""What the autopilot is told (Senses) and what it may ask for (Command).

Lawn frame: metres, x and y on the map, heading in radians anticlockwise from +x.
Body frame: "fwd" towards the camera, "left" to the robot's left, both from the corkscrew axis.
"""
from dataclasses import dataclass


@dataclass(slots=True)
class Senses:
    t: float = 0.0                      # s, the robot's own clock
    age: float = 0.0                    # s, age of the oldest message of the sensors that are always on
    servo_age: float = 0.0              # s, the same for the servos' answers. They have no supply while the motors are off
    fix: tuple | None = None            # (x, y) when the receiver reports a full-accuracy fix, else None
    odom: tuple = (0.0, 0.0)            # (fwd, left) metres travelled since the last message, by the wheels
    yaw: float = 0.0                    # motion sensor heading; its zero is arbitrary and it drifts
    speed: float = 0.0                  # m/s, how fast the wheels turn, also backwards and on the spot: never negative
    tilt: float = 0.0                   # degrees from level, whichever way: never negative
    lifted: bool = False                # the shell hangs from its mounts, or the range sensors have lost the ground
    bumper: str = ""                    # "", "front", "rear", "left" or "right"
    stop_button: bool = False           # the red button's second contact; a broken wire reads as pressed
    start_button: bool = False          # the green button's contact is closed just now
    presses: int = 0                    # proper presses of it since power-on, counted by the motor controller with safety.Button
    echo: tuple | None = None           # (distance, bearing) of the nearest object ahead, from the screw axis
    detections: tuple = ()              # ((fwd, left), ...) crowns in this camera frame
    mark: tuple | None = None           # (fwd, left, turn) of the dock's printed mark when the camera sees it; turn: how far to
                                        # turn left to face the dock squarely
    foot_closed: bool = False           # crank locked at the bottom, and all three feelers in the foot ring have closed on the ground
    foot_up: bool = True                # crank locked at the top
    carriage: float = 0.0               # mm below its top position; in the first few mm the screw tips upright
    turns: float = 0.0                  # screw turns since power-on, positive screwing in
    spindle_a: float = 0.0
    lift_a: float = 0.0                 # both lift servos together
    paddle: float = 22.0                # degrees from its place at the front of the bin
    volts: float = 12.4
    since_sunrise: float = 240.0        # minutes
    to_sunset: float = 480.0            # minutes
    on_dock: bool = False               # a sensor in the nose sees the magnet in the dock
    homed: bool = True                  # the controller knows how high the lift is: its Turns.known. Not after losing its own power, when the
                                        # lift's servo was silent on the move, or when somebody has wound it by hand. Until it has been at
                                        # the top. Counts only while the servos answer
    counted: bool = True                # the same for the turns of the screw. False until the computer has sent "recount"
    controller: str = ""                # why the motor controller has stopped until a person presses start
    tool: str = "corkscrew"             # read from the resistor in the tool's plug; "" when unknown


@dataclass(slots=True)
class Command:
    fwd: float = 0.0                    # m/s
    left: float = 0.0                   # m/s
    turn: float = 0.0                   # rad/s
    foot: str = "up"                    # "up", "down" or "hold"
    paddle: str = "pack"                # "front", "pack", "half", "out" or "hold"; "pack" presses gently
    feed: float = 0.0                   # carriage speed in mm/s, positive down
    rpm: float = 0.0                    # screw, positive screwing in
    torque: float = 0.0                 # spindle servo torque limit, N.m
    lift_torque: float = 0.0            # torque limit of each lift servo, N.m; set by the interlocks
    power: bool = True                  # supply of all motors; the interlocks may refuse it
    limp: bool = False                  # the supply has only just come on: no servo may hold or move yet; set by the interlocks
    flash: bool = False                 # the lamps flash: it is about to move
    recount: bool = False               # nothing is on the screw and the disc is back at its tip: count the screw's turns anew from there

    @property
    def drives(self):
        return bool(self.fwd or self.left or self.turn)
