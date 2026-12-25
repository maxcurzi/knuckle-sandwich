"""Settings. The first block comes from params.toml; the rest are the autopilot's own choices."""
import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Config:
    # from params.toml
    hours: float
    lane: float
    search_speed: float
    keep_out: float
    keep_out_drop: float
    no_fix_limit: float
    sun_margin: float
    depth: float                        # mm the coil is fed below the foot
    pitch: float                        # mm
    air_gap: float                      # mm of carriage travel from the top to the grass, foot down
    tip_travel: float                   # mm, the first part of it, in which the screw tips upright
    coil_turns: float                   # turns that wind the release disc from the top of the coil to its tip
    snug: float                         # turns without feed after the first turn
    lag: float                          # after that the feed is this share slower than the pitch
    first_rpm: float                    # of the screw
    screw_rpm: float
    slow_lift: float                    # mm/s
    fast_lift: float
    yaw_limit: float                    # rad; when the robot turns further than this, the soil is too firm
    lean_limit: float                   # degrees
    slope_limit: float                  # degrees
    spindle_limit: float                # N.m at the servo
    spindle: dict
    top_torque: float                   # N.m at the servo for pushing the weed off
    push_torque: float                  # N.m per lift servo above its own friction, on the way down: about 40 to 70 N
    raise_torque: float                 # and on the way up, to pull the weed
    steer_limit: float                  # rad
    max_weeds: int                      # in the bin
    full_deg: float                     # the paddle must reach this, or the bin is full
    half_deg: float
    out_deg: float
    locked_deg: float                   # below this the back door is locked
    pack_strokes: int
    sweeps: int
    reserve: float                      # share of the battery kept back
    turn_room: float                    # m of room below which a turn could swing a body corner over the edge
    mark_ahead: float                   # m from the screw to the dock's mark when docked
    dock_reach: tuple                   # m ahead of the screw where the dock begins and ends then
    dock_half: float                    # m, half the dock's width
    drop_columns: int                   # places for the weeds on the mat, along the lawn's edge...
    drop_rows: int                      # ...and from there inward
    drop_across: float                  # m between two columns
    drop_inward: float                  # m between two rows
    drop_first: float                   # m from the lawn's edge to the screw at the outermost places
    drop_rim: float                     # m that the mat reaches beyond the heaps
    drop_turn: float                    # m in front of the innermost row where it turns, beside the mat
    beside: float                       # m from the screw to a heap that it passes in a straight line

    # driving
    travel_speed: float = 0.30          # m/s between places, no searching
    creep_speed: float = 0.08           # m/s while closing in on a crown
    turn_rate: float = 1.2              # rad/s on the spot
    fence_slack: float = 0.04           # m the estimate may stray past the planned limit before driving is cut
    echo_stop: float = 0.45             # m from the screw axis
    echo_wait: float = 20.0             # s before an object ahead is treated as part of the lawn
    back_speed: float = 0.15            # m/s tail first onto the mat: no sensor looks back, only the bumper feels
    mat_margin: float = 0.10            # m that the screw keeps from the mat in all other work, so that no corner swings over a heap
    heap: tuple = (0.21, 0.06, 0.10)    # m that a heap reaches behind the screw's place, ahead of it, and to either side. In a small
                                        # run of ../handover 24 weeds lay 3 to 21 cm behind it, up to 11 cm to the side and 3 cm high
    idle: float = 60.0                  # s: it wants to work, but nothing moves for this long. Then it does something else
    idle_tries: int = 3                 # and when that has happened so often within ten minutes, it calls for help
    back_outs: int = 15                 # times to back out of places without a fix on one way home before calling for help. In 32
                                        # simulated runs with a poor fix along an edge it never needed more than 4. Each costs half a minute
    fresh_starts: int = 5               # times to forget its own marks (poor fix, objects) when they shut it in
    outvoted: float = 20.0              # s of fixes that agree with each other but not with the own estimate, standing still. Then it
                                        # believes them, but only if a push or a slip explains the difference, see Locator.outvoted
    slip_tries: int = 3                 # times that its wheels turn and it stays in the same place, before it calls for help
    drops: int = 5                      # breaks of the motors' supply that end by themselves, in ten minutes. After more it calls for help
    fix_wait: float = 30.0              # s to stand and wait for a position fix before backing out
    fix_wait_last: float = 300.0        # s at the last good place before calling for help

    # weeds
    hits_needed: int = 3                # camera frames before a rosette counts
    match: float = 0.08                 # m, two sightings closer than this are the same plant
    near_look: float = 0.156            # m ahead of the screw where the crown is measured; it leaves view at about 0.13
    look_frames: int = 12
    look_share: float = 0.5             # share of frames that must show the plant
    check_back: float = 0.24            # m to back up to see the hole, in the middle of the picture: a weed that fell off lies near it
    tries: int = 2
    weed_time: float = 90.0             # s to allow for one more weed before the time is up

    # pulling
    travel: float = 11.0                # mm/s, carriage through the air
    shakes: int = 4
    stall_s: float = 1.2                # no deeper for this long: give up and unscrew
    firm_streak: int = 3                # pulls in a row stopped by hard soil before giving up for the day
    empty_step: float = 0.06            # m to move on after each stroke of the paddle
    dock_tries: int = 5                 # times to back out and come in again when the contacts do not touch
    dock_off: float = 0.005             # m to one side that is good enough for the contacts
    dock_fix: float = 0.15              # m that a fix may be off while it stands in the dock. More, and the receiver is wrong, or somebody
                                        # has moved its base antenna: then it does not leave
    charge_rise: float = 0.15           # V that the battery's voltage jumps up at least when the charger is connected
    top_up: float = 2400.0              # s to stay after the voltage has stopped rising. The charger's 40 W lift the reading by 0.3 to
                                        # 0.45 V, so at its limit the battery is only 80 to 90 % full. From then on the current falls,
                                        # but the robot has no sensor for it, so it waits for a time. Guess
    charge_flat: float = 0.02           # V: so much more within top_up still counts as rising. Before the limit it takes a minute at most
    charge_max: float = 6 * 3600.0      # s: 52 Wh at 40 W take two hours with the top-up. After three times that something is wrong

    # safety
    tilt_off: float = 20.0              # degrees, from the spec
    tilt_level: float = 12.0            # degrees, limit to start a pull
    max_age: float = 0.3                # s, stale sensors, or no new command from the computer
    lost: float = 2.0                   # s without sensors, or without the computer: a person has to look
    wake: float = 1.0                   # s that the servos get to answer after their supply has come on; they need about 0.1, guess
    rest: float = 0.5                   # s the supply stays open at least, so that it is really off: the watchdog's pump needs up to 0.4
    press_open: float = 0.5             # s the start button must have been open before a press...
    press_short: float = 0.2            # ...and then closed, without a break: longer than a flicker of a damp wire...
    press_long: float = 3.0             # ...and shorter than a wire that shorts for good
    flash: float = 3.0                  # s the lamps flash before the first motion after a press, before it leaves the dock...
    calm: float = 10.0                  # ...and whenever nothing has moved for this many s
    press_lasts: float = 600.0          # s after a press of start in which it may leave the dock; later it wants a new one
    go_on_after_charge: bool = True     # one press is good for the whole lawn: after charging, also overnight, it goes on by itself
    raise_max: float = 5.0              # s to raise a lift that stands a little below its top; the way takes at most 2.5
    ease_away: float = 0.05             # m to creep away from the place where something touched it
    ease_s: float = 5.0                 # s at most for that. At full speed it needs 9 cm to stop, and has to take those back first
    touch_max: float = 10.0             # s, a touch that lasts longer is not a touch: call for help
    hands_off: float = 2.0              # s without a touch before anything goes on
    count_lift: tuple = (1.8, 0.1, True)        # for safety.Turns. Turns a second: 11 mm/s need 1.4, no more than 106 rpm are possible. Turns it may
                                        # move without a supply: 0.8 mm, guess. True: at the top it stands against an end
    count_screw: tuple = (1.0, 0.25)    # the servo makes 1.5 turns per turn of the screw, which never turns faster than 40 rpm; guess
    air_torque: float = 0.3             # N.m while the tip is above ground
    jam_s: float = 0.4                  # s without getting any lower through the air: something is in the way
    hang_s: float = 4.0                 # s without getting any higher: something holds the lift
    leaning_max: int = 3                # times in a row that the screw does not stand up. Nothing on the lawn reaches it there, so it is the tower
    uneven_max: int = 5                 # places in a row where the foot does not close: more likely the foot than the lawn
    park: float = 0.0                   # share of a turn at which the disc's leaf stands just below its rib
    catch: float = 0.07                 # turns until the leaf has caught the rib
    tool: str = "corkscrew"             # the tool these settings are for
    rocks: int = 6                      # tries to rock a sticky plug of soil loose before calling for help
    still: float = 0.005                # m/s counts as stopped
    volts_floor: float = 9.6            # stop where it stands
    volts_top: float = 13.0             # three lithium cells end at 12.6; more is a broken reading
    state_max: float = 600.0            # s, no single step of the work takes this long: call for help

    @classmethod
    def load(cls, p, **own):
        m, pull, bin_, drop = p["mission"], p["pull"], p["bin"], p["drop"]
        return cls(**dict(
            hours=m["hours"], lane=m["lane"], search_speed=m["search_speed_mps"], keep_out=m["keep_out"],
            keep_out_drop=m["keep_out_drop"], no_fix_limit=m["no_fix_limit_m"], sun_margin=m["sun_margin_min"],
            depth=pull["to"], pitch=p["screw"]["pitch"],
            air_gap=p["lift"]["stroke_on_mast"] - p["screw"]["depth"], tip_travel=p["tip"]["top_travel"],
            coil_turns=p["screw"]["release_turns"], snug=pull["snug"], lag=pull["lag"],
            first_rpm=pull["first_rpm"], screw_rpm=pull["rpm"], slow_lift=pull["slow_lift"], fast_lift=pull["fast_lift"],
            yaw_limit=math.radians(pull["yaw_limit"]), lean_limit=pull["lean_limit"], slope_limit=pull["max_slope_deg"],
            spindle_limit=p["screw"]["spindle_limit"], spindle=p["servos"]["spindle"], top_torque=p["screw"]["release_limit"],
            push_torque=p["lift"]["push_limit"], raise_torque=p["lift"]["pull_limit"],
            steer_limit=math.radians(p["wheel"]["steer_limit_deg"]), max_weeds=bin_["max_weeds"], full_deg=bin_["full"],
            half_deg=bin_["half"], out_deg=bin_["out"], locked_deg=bin_["locked"], pack_strokes=bin_["pack_strokes"], sweeps=bin_["sweeps"],
            reserve=1 - p["battery"]["usable"],
            mark_ahead=p["dock"]["mark_ahead"] / 1000, dock_reach=(p["dock"]["near"] / 1000, p["dock"]["far"] / 1000), dock_half=p["dock"]["half_width"] / 1000,
            drop_columns=drop["columns"], drop_rows=drop["rows"], drop_across=drop["across"] / 1000, drop_inward=drop["inward"] / 1000,
            drop_first=drop["first"] / 1000, drop_rim=drop["rim"] / 1000, drop_turn=drop["turn"] / 1000,
            beside=p["body"]["width"] / 2000 + 0.03,        # 3 cm for a wrong position
            turn_room=math.hypot(p["body"]["length"], p["body"]["width"]) / 2000 + 0.03 - m["keep_out"]) | own)   # 3 cm for a wrong position

    @property
    def mat(self):
        """Length along the lawn's edge and depth of the mat that the places need, m."""
        inward = self.drop_first + (self.drop_rows - 1) * self.drop_inward + 2 * self.drop_rim
        return self.drop_columns * self.drop_across + 2 * self.drop_rim, inward

    def spindle_torque(self, amps):
        """Torque estimate from the spindle servo's current."""
        s = self.spindle
        return max(0.0, (amps - s["no_load_a"]) / (s["stall_a"] - s["no_load_a"]) * s["stall"])
