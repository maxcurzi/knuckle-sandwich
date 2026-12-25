"""A desk machine that shakes four jars of paint: a motor, a belt, a crank and a tray on two rods. It is the sample for open designs, so it uses everything a program can write."""
import math

from knuckle.kit import material

import mechanism as mech


def design(d):
    # ---- what was asked for
    n, jar, rate = d.ask("jars"), d.ask("jar_g"), d.ask("rate_per_min")

    # ---- six groups, so six slabs and Build
    d.group("tray", "Tray and jars", "Tray", "Holds the jars while they go back and forth", facts=[("num:accel_ms2", "at each end of the stroke"), ("num:moving_g", "on the move"), ("check:tip", "to hold a jar upright")])
    d.group("crank", "Crank and rod", "Crank", "Turns the motor's circle into a stroke")
    d.group("drive", "Motor and belt", "Drive", "Three turns of the motor for one shake", facts=[("num:motor_rpm", "at the motor"), ("check:torque", "of the motor's torque used"), ("check:teeth", "teeth in mesh")])
    d.group("frame", "Base and guide rods", "Frame", "Keeps everything in line and stays where it is")
    d.group("control", "Box with the speed knob", "Control", "One knob, one switch, 24 volts")
    d.group("guard", "Cover over the crank", "Guard", "Keeps fingers out of the crank", facts=[("num:gap_mm", "is the widest gap"), ("check:interlock", "the motor stops when it opens")])

    # ---- what the design decides
    rod_d = d.choose("rod_mm", 6, [6, 8, 10], title="Diameter of the guide rods", note="6 mm rods are light, and they turn out to be too soft", group="frame")
    span = d.param("span_mm", 190, "mm", lo=180, hi=240, step=5, title="Distance between the posts", group="frame")
    r = d.param("crank_mm", 20.5, "mm", lo=10, hi=40, step=0.5, title="Radius of the crank", group="crank")
    rod_l = d.param("link_mm", 110, "mm", lo=70, hi=160, step=5, title="Length of the connecting rod", group="crank")
    big = d.param("teeth_big", 60, "", lo=40, hi=80, step=4, title="Teeth on the crank's pulley", group="drive")
    small = d.param("teeth_small", 20, "", lo=16, hi=30, step=2, title="Teeth on the motor's pulley", group="drive")
    belt = d.choose("belt_mm", 200, [180, 188, 200, 220, 232], title="Length of the closed belt", group="drive")
    pocket = d.param("pocket_mm", 18, "mm", lo=6, hi=30, step=1, title="Depth of the pockets for the jars", group="tray")
    d.assume("table", "The machine stands on a dry wooden or laminate desk. The friction of its feet is taken as 0.6.")
    d.assume("jars", "A jar is 44 mm wide and 60 mm high, and its weight sits in the middle.")

    # ---- the stroke
    w = rate * 2 * math.pi / 60
    a_max = max(abs(mech.accel(i / 180, r, rod_l, w)) for i in range(180))
    d.num("accel_ms2", a_max, "m/s2", "Hardest push on the tray", "crank radius times speed squared, with the lean of the rod", group="tray")
    carried = n * jar + 330
    d.num("moving_g", carried, "g", "Mass that moves", "the jars, and 330 g for the tray, its bearings and the rod", confidence="estimate", group="tray")
    way = [mech.tray_mm(i / 72, r, rod_l) for i in range(72)]
    d.check("stroke", "Stroke of the tray", max(way) - min(way), answers="stroke_mm", how="Farthest point minus nearest point over one turn of the crank", group="crank")
    d.check("tip", "Height a jar needs in its pocket", max(0, 30 - 22 * 9.81 / a_max), at_most=pocket, unit="mm", how="A jar tips when the push at half its height beats its weight at its rim. The pocket has to reach above the point where both are equal.", group="tray")

    d.holds("rate_per_min", "Shakes a minute before something else gives", group="drive", domain="control")
    push = carried / 1000 * a_max
    d.num("push_n", push, "N", "Force in the connecting rod", "moving mass times acceleration", group="crank")
    lean = math.degrees(math.asin(r / rod_l))
    d.check("lean", "Lean of the rod", lean, at_most=20, unit="deg", how="More than this and the tray is pushed against its guides instead of along them", group="crank")

    # ---- the drive
    ratio = big / small
    rpm = rate * ratio
    d.num("motor_rpm", rpm, "rpm", "Speed of the motor", "shakes a minute times the ratio of the pulleys", group="drive")
    drag = 0.02 * carried / 1000 * 9.81
    peak = max(abs(mech.torque(i / 180, r, rod_l, w, carried / 1000, drag)) for i in range(180))
    at_motor = peak / ratio / 0.95
    d.num("crank_nm", peak, "Nm", "Highest torque on the crank", "force in the rod times its lever, once round", group="crank")
    can = 0.42 / (1 + (rpm / 900) ** 2)
    d.check("torque", "Torque asked of the motor", at_motor / can * 100, at_most=60, unit="%", how="Share of what a 42 mm stepper gives at this speed. Its curve is a guess until it has been measured, so nearly half is kept back.", domain="electrical", confidence="estimate", group="drive")
    c = mech.centres(belt, big * 2 / math.pi, small * 2 / math.pi)
    mesh = small * (0.5 - (big - small) * 2 / math.pi / (2 * math.pi * c))
    d.check("teeth", "Teeth in mesh on the small pulley", mesh, at_least=6, how="Below six teeth the belt has to be rated down", unit="", group="drive")
    amps = 0.9
    watts = 2 * amps ** 2 * 2.8 + peak * w * 0.5 / 0.6 + 1.5
    d.num("watts", watts, "W", "Power from the socket", "copper loss of the motor, the work on the tray, and the board", confidence="estimate", group="control")
    d.check("supply", "Current from the 24 V supply", watts / 24, at_most=1.5 * 0.8, unit="A", how="Four fifths of what a 36 W supply gives", domain="electrical", confidence="estimate", group="control")

    # ---- the rods: the one that fails
    E = material("steel")["E_mpa"]
    down = (carried / 1000 * 9.81) / 2                                                        # each rod carries half
    sag = down * span ** 3 / (48 * E * math.pi * rod_d ** 4 / 64)
    d.check("sag", "Sag of the guide rods", sag, at_most=0.05, unit="mm", how="A round bar on two posts with the load in the middle. More play than this and the bearings start to rattle.", group="frame", uses=["param:rod_mm", "param:span_mm", "part:rods"])

    # ---- the guard
    d.num("gap_mm", 4, "mm", "Widest gap in the guard", "from the drawing", group="guard")
    d.check("finger", "Gap a finger could reach through", 4, at_most=6, unit="mm", how="A child's finger does not pass a slot of 6 mm", domain="safety", group="guard")
    d.check("interlock", "The motor stops when the guard opens", ok=True, how="A magnet in the guard holds a switch in the motor's supply closed", domain="safety", group="guard")
    d.check("noise", "Noise at one metre", None, answers="noise_db", how="Nobody can say this before the machine runs. Measure it with a phone at one metre.", domain="acoustic", confidence="unknown", group="drive")
    d.goal(minimise="sag")
    if d.quick:
        return

    # ---- from here on the shapes, the slow tools and the paper
    import shapes as S
    from shapes import Pos, Rot
    cx, z_belt, z_disc, z_rod, z_axis, top = -70.0, 48.0, 60.0, 70.0, 60.0, 74.0
    xs = cx + r + rod_l                                                                       # the small end of the rod
    xt = xs + 58                                                                              # the middle of the tray
    my = c
    x_left, x_right = 0.0, span
    d.driver("crank", "Crank", turns=1, rpm=rate)
    d.driver("guard", "Guard", turns=0.28, rpm=6)
    d.driver("knob", "Speed knob", turns=0.75, rpm=8)
    steps = [i / 48 for i in range(49)]
    slide = dict(driver="crank", kind="slide", axis=(1, 0, 0), curve=[(t, mech.tray_mm(t, r, rod_l)) for t in steps])
    ride = dict(driver="crank", kind="slide", axis=(1, 0, 0), ratio=0, carried_by="tray")
    spin = dict(driver="crank", kind="turn", axis=(0, 0, 1), origin=(cx, 0, 0), ratio=1)

    # frame
    base = S.plate(-118, 218, -100, 100, 8, 9, 14)
    d.part("base", "Base plate", base, "plywood", made="cut", group="frame", explode=(0, 0, -60))
    d.buy("feet", "Rubber foot, 20 mm", 0.35, qty=4, mass_g=6, shape=S.rod_z(20, 8), at=[(-98, -80, 0), (-98, 80, 0), (198, -80, 0), (198, 80, 0)], group="frame", colour="#26282C", explode=(0, 0, -95))
    post = S.Box(18, 26, 56, align=S.LOW) - Pos(0, 0, z_axis - 17) * Rot(0, 90, 0) * S.Cylinder(rod_d / 2 + 0.1, 30)
    d.part("posts", "Post for a guide rod", post, "PETG", group="frame", walls=4, infill=40, at=[(x, y, 17) for x in (x_left, x_right) for y in (-45, 45)], explode=(0, 0, 0))
    rod = Rot(0, 90, 0) * S.Cylinder(rod_d / 2, span + 18)
    d.part("rods", "Guide rod", rod, "stainless", made="hand", group="frame", price_gbp=3.20, at=[((x_left + x_right) / 2, y, z_axis) for y in (-45, 45)], explode=(0, 0, 45))

    # tray
    plate = S.plate(xt - 50, xt + 50, -58, 58, top, 5)
    riser = Pos(xt - 45, 0, 64) * S.Box(10, 20, top - 64, align=S.LOW)
    tongue = Pos(xt - 54, 0, 64) * S.Box(22, 14, 5, align=S.LOW) - Pos(xs, 0, 60) * S.rod_z(5.1, 20)
    tray = plate + riser + tongue
    for y in (-45, 45):
        tray = tray + Pos(xt, y, z_axis - 11) * S.Box(76, 24, top - z_axis + 11, align=S.LOW) - Pos(xt, y, z_axis) * Rot(0, 90, 0) * S.Cylinder(7.6, 80)
    spots = [(xt + x, y, top + 5) for x in (-25, 25) for y in (-28, 28)][: int(n)]
    for x, y, z in spots:
        tray = tray + Pos(x, y, z) * S.ring(49, 45, pocket)
    d.part("tray", "Tray", tray, "PETG", group="tray", colour="#E0A030", walls=4, infill=25, motion=slide, explode=(20, 0, 80))
    d.buy("bearings", "Linear ball bearing LM6UU" if rod_d == 6 else "Linear ball bearing", 1.60, qty=4, mass_g=8, shape=Rot(0, 90, 0) * (S.Cylinder(7.5, 24) - S.Cylinder(rod_d / 2 + 0.05, 24)), at=[(xt + x, y, z_axis) for x in (-22, 22) for y in (-45, 45)],
          group="tray", colour="#A9ADB4/metal", motion=ride, explode=(20, 0, 62))
    glass = S.rod_z(44, 52) + Pos(0, 0, 52) * S.rod_z(36, 8)
    d.buy("jar", "Jar of paint", 0, qty=n, mass_g=jar, shape=glass, at=spots, group="tray", colour="#CBE3DF", motion=ride, explode=(20, 0, 135), note="Yours: not part of the cost")
    d.buy("lids", "Lid of a jar", 0, qty=n, mass_g=0, shape=S.rod_z(40, 9), at=[(x, y, z + 60) for x, y, z in spots], group="tray", colour="#B3433A", motion=ride, explode=(20, 0, 160), note="Comes with the jar")

    # crank
    d.part("house", "Bearing house", Pos(cx, 0, 17) * (S.rod_z(34, 26) + S.Box(64, 14, 5, align=S.LOW)) - Pos(cx, 0, 16) * S.rod_z(22.1, 8.2) - Pos(cx, 0, 35.9) * S.rod_z(22.1, 8) - Pos(cx, 0, 10) * S.rod_z(12, 40), "PETG", group="crank", colour="#3F6FA8", walls=5, infill=40, explode=(-60, 0, 0))
    d.buy("ball", "Ball bearing 608", 0.90, qty=2, mass_g=12, shape=S.ring(22, 8.1, 7), at=[(cx, 0, 17.1), (cx, 0, 36)], group="crank", colour="#A9ADB4/metal", motion=spin, explode=(-60, 0, 22))
    d.part("shaft", "Crank shaft", Pos(cx, 0, 18) * S.rod_z(8, 50), "steel", made="hand", group="crank", price_gbp=1.10, motion=spin, explode=(-60, 0, 50))
    disc = Pos(cx, 0, z_disc) * (S.rod_z(60, 8) - S.rod_z(8.1, 8)) - Pos(cx + r, 0, z_disc) * S.rod_z(6.1, 8) - Pos(cx - 17, 0, z_disc) * S.rod_z(14, 8)
    d.part("disc", "Crank disc", disc, "PAHT-CF", group="crank", colour="#D2553B", infill=60, motion=spin, explode=(-60, 0, 85))
    d.buy("pin", "Dowel pin 6 x 20", 0.20, mass_g=4.4, shape=Pos(cx + r, 0, z_disc) * S.rod_z(6, 17), group="crank", kind="fastener", motion=spin, explode=(-60, 0, 108))
    d.part("link", "Connecting rod", Pos(0, 0, z_rod) * S.link(cx + r, xs, 6, 6), "PAHT-CF", group="crank", infill=100, explode=(-60, 0, 125),
           motion=dict(driver="crank", kind="turn", axis=(0, 0, 1), origin=(xs, 0, 0), curve=[(t, mech.rod_turn(t, r, rod_l)) for t in steps], carried_by="tray"))
    d.buy("wrist", "Dowel pin 5 x 14", 0.18, mass_g=2.2, shape=Pos(xs, 0, 64) * S.rod_z(5, 14), group="crank", kind="fastener", motion=ride, explode=(-40, 0, 125))
    for a, b, why in (("wrist", "link", "The pin turns in the rod"), ("pin", "link", "The pin turns in the rod")):
        d.may_overlap(a, b, why)

    # drive
    big_d, small_d = big * 2 / math.pi, small * 2 / math.pi
    d.buy("motor", "Stepper motor, 42 mm, 0.42 Nm", 11.50, mass_g=280, shape=Pos(cx, my, 17) * (S.fillet(S.Box(42, 42, 30, align=S.LOW).edges().filter_by(S.Axis.Z), 5) + S.rod_z(22, 32) + S.rod_z(5, 42)), group="drive", colour="#3A3D42", explode=(-60, 70, 0))
    d.buy("pulley_small", "Belt pulley, 20 teeth", 1.90, mass_g=9, shape=Pos(cx, my, z_belt + 1.1) * S.pulley(small_d, 5.1, 9), group="drive", colour="#C9CCD1/metal", explode=(-60, 70, 55),
          motion=dict(driver="crank", kind="turn", axis=(0, 0, 1), origin=(cx, my, 0), ratio=ratio))
    d.part("pulley_big", "Belt pulley, 60 teeth", Pos(cx, 0, z_belt) * S.pulley(big_d, 8.1, 10), "PETG", group="drive", colour="#4C8C5A", infill=60, motion=spin, explode=(-60, 70, 95))
    d.buy("belt", "Closed belt GT2, 200 mm", 2.40, mass_g=3, shape=Pos(0, 0, z_belt + 2.5) * S.belt((cx, 0), (cx, my), big_d, small_d, 6), group="drive", colour="#26282C", explode=(-60, 70, 120))
    d.buy("screws", "Screw M3 x 8", 0.04, qty=12, mass_g=0.8, group="drive", kind="fastener", note="Not drawn")

    # control
    box = S.shell(-116, -26, -96, -42, 17, 50, 2.4) - Pos(-50, -69, 40) * S.rod_z(6.4, 20)
    d.part("box", "Box for the board", box, "PETG", group="control", colour="#4A4C52", explode=(0, -90, 20))
    d.buy("board", "Stepper driver and controller", 9.80, mass_g=24, shape=Pos(-78, -69, 22) * (S.Box(56, 38, 1.6, align=S.LOW) + Pos(-14, 0, 1.6) * S.Box(16, 16, 3, align=S.LOW) + Pos(16, 8, 1.6) * S.Box(9, 12, 8, align=S.LOW)), group="control", kind="module", explode=(0, -90, -22))
    d.buy("knob", "Rotary knob with switch", 1.70, mass_g=11, shape=Pos(-50, -69, 50.2) * (S.rod_z(22, 13) - Pos(0, 9, 9) * S.Box(2.4, 8, 6, align=S.LOW)), group="control", colour="#E0A030", explode=(0, -90, 62),
          motion=dict(driver="knob", kind="turn", axis=(0, 0, 1), origin=(-50, -69, 0), ratio=-1))
    d.buy("supply", "Plug-in supply 24 V, 1.5 A", 8.90, mass_g=0, group="control", note="Stands on the floor, so it is not drawn and not weighed")
    d.buy("wires", "Wire, 0.5 mm2, red and black, 1 m", 0.60, mass_g=12, group="control", kind="wire", shape=Pos(-22, -30, 17) * S.Box(3, 40, 3, align=S.LOW))

    # guard
    lid = S.shell(-112, -34, -36, 86, 17.2, 88, 2.4) - Pos(-34, 0, z_disc + 2) * S.Box(30, 56, 24, align=S.LOW)
    for x in range(5):
        lid = lid - Pos(-98 + x * 12.5, 25, 80) * S.Box(4, 92, 20, align=S.LOW)
    for y in range(9):
        lid = lid - Pos(-34, -24 + y * 12.5, 26) * S.Box(20, 4, 28, align=S.LOW)
    d.part("lid", "Guard with slots", lid, "PC", group="guard", colour="#C9D3D8", walls=3, explode=(-60, 0, 210), motion=dict(driver="guard", kind="turn", axis=(0, -1, 0), origin=(-112, 0, 17.2), ratio=1))
    d.buy("reed", "Reed switch with magnet", None, mass_g=5, shape=Pos(-73, 93, 17) * S.Box(26, 10, 8, align=S.LOW), group="guard", kind="module", explode=(-60, 60, 160), note="No price found yet")

    # ---- a second opinion from a tool
    I = d.tools.frame(nodes={"a": (0, 0, 0), "m": (span / 2, 0, 0), "b": (span, 0, 0)},
                      bars=[{"id": "left", "from": "a", "to": "m", "E": E, "yield": 210, "section": ("round", rod_d)}, {"id": "right", "from": "m", "to": "b", "E": E, "yield": 210, "section": ("round", rod_d)}],
                      fixed={"a": "xyzX", "b": "yz"}, loads=[{"node": "m", "f": (0, 0, -down)}], title="One guide rod with half the tray on it", uses=["check:sag", "part:rods"])
    d.check("sag_frame", "Sag of the guide rods, worked out by a frame program", I["max_mm"], at_most=max(sag * 1.05, 0.05), unit="mm", how="The same rod as two beam elements. It has to agree with the formula within 5 %.", group="frame", uses=["part:rods"], evidence="run:frame-1")

    # ---- the whole machine
    kg, gbp = d.mass_g() / 1000, d.bought_gbp() + 2 * 3.20 + 1.10
    d.check("mass", "Mass of the machine with full jars", kg, answers="mass_kg", how="Shapes times density, and the bought parts by their data", group="frame")
    d.check("walk", "Force that could make it walk over the desk", push, at_most=0.6 * kg * 9.81, unit="N", how="The push of the tray against the friction of the feet", confidence="estimate", group="frame")
    d.check("cost", "Cost of bought parts and steel", gbp, answers="cost_gbp", how="Round figures from memory. Nobody has looked them up in a shop. Filament and plywood come on top, see Build", domain="cost", confidence="estimate")
    d.check("width", "Width on the desk", 336, answers="width_mm", how="Length of the base plate", group="frame")

    # ---- the block diagram
    d.block("motor_b", "Motor", "drive", "Turns", ["part:motor", "num:motor_rpm"])
    d.block("belt_b", "Belt 3 to 1", "drive", "Slows it down", ["part:belt", "check:teeth"])
    d.block("board_b", "Driver board", "control", "Feeds the motor", ["part:board"])
    d.block("knob_b", "Knob", "control", "Sets the speed", ["part:knob"])
    d.link("knob_b", "board_b", "signal", "speed")
    d.link("control", "drive", "power", f"{watts:.0f} W", "num:watts")
    d.link("motor_b", "belt_b", "motion", f"{rpm:.0f} rpm", "num:motor_rpm")
    d.link("drive", "crank", "motion", f"{rate:.0f} rpm", "check:torque")
    d.link("crank", "tray", "force", f"{push:.1f} N", "num:push_n")
    d.link("tray", "frame", "force", f"{2 * down:.0f} N down", "check:sag")
    d.link("guard", "control", "signal", "open or shut", "check:interlock")

    # ---- charts, one of each kind
    deg = [i * 5 for i in range(73)]
    d.chart("push", "Push on the tray over one turn", deg, {"with a 110 mm rod": [mech.accel(x / 360, r, rod_l, w) for x in deg], "with an endless rod": [-r / 1000 * w ** 2 * math.cos(math.radians(x)) for x in deg]}, "crank", "°", "acceleration", "m/s2", quiet=["with an endless rod"], group="crank",
            how="Closed form", entities=["num:accel_ms2"])
    d.chart("sag_by_rod", "Sag for three rods", ["6 mm", "8 mm", "10 mm"], {"sag": [down * span ** 3 / (48 * E * math.pi * x ** 4 / 64) for x in (6, 8, 10)]}, "guide rod", "", "sag", "mm", kind="bars", marks=[{"y": 0.05, "label": "at most 0.05 mm"}], group="frame", entities=["check:sag"])
    speeds = [100 + 50 * i for i in range(23)]
    d.chart("motor", "What the motor gives and what it has to give", speeds, {"stepper, a guess": [0.42 / (1 + (x / 900) ** 2) for x in speeds], "asked for": [at_motor if abs(x - rpm) < 25 else None for x in speeds]}, "motor speed", "rpm", "torque", "Nm", kind="scatter", group="drive", entities=["check:torque"])
    cycles = [10 ** (4 + i / 6) for i in range(25)]
    d.chart("wear", "Load a dowel pin stands for this many shakes", cycles, {"pin of 6 mm": [900 * (1e6 / x) ** 0.12 for x in cycles]}, "shakes", "", "load", "N", x_log=True, y_log=True, marks=[{"y": push, "label": f"it gets {push:.0f} N"}], group="crank", how="A usual slope for steel, not a measurement")

    # ---- files, dangers, steps, doubts
    d.file("firmware/main.cpp", f"""// Speed knob to step rate, with a soft start.
constexpr float TOP_RPM = {rpm:.0f};      // of the motor: {rate:.0f} shakes a minute
constexpr float RAMP_S = 2.0;
void setup() {{}}
void loop() {{}}
""", "Firmware of the speed knob", group="control")
    d.hazard("pinch", "The crank can crush a finger", "Fit the guard before the supply is plugged in, and check that opening it stops the motor", group="guard")
    d.hazard("glass", "A jar that breaks throws glass and paint", "Use jars without cracks and close the lids tight", group="tray")
    d.step("Drill the base", "Put the paper template on the plate and drill the holes for the posts, the bearing house and the motor.", ["base", "feet"], ["hand drill"], 20, "The feet stand flat on the table.")
    d.step("Set the posts and the rods", "Push the rods into two posts, slide the bearings on, then add the other two posts. Screw all four down with M3 x 8 screws.", ["posts", "rods", "bearings", "screws"], ["hex key 2.5 mm"], 15, "The bearings run from end to end without a rub.")
    d.step("Build the crank", "Press the bearings into their house, the shaft into the bearings and the disc on the shaft. The pin goes into the disc.", ["house", "ball", "shaft", "disc", "pin", "pulley_big"], ["small hammer", "wood block"], 20, "The disc spins on for a few turns when you flick it.")
    d.step("Fit motor and belt", "Screw the motor down with its slots loose, lay the belt around both pulleys, pull the motor outwards and tighten it.", ["motor", "pulley_small", "belt"], ["hex key 2.5 mm"], 15, "The belt gives about 3 mm when you press it in the middle.")
    d.step("Join the tray", "Click the tray over the bearings and pin the rod to its tongue and to the disc.", ["tray", "link", "wrist"], ["pliers"], 10, "One turn of the disc by hand moves the tray 41 mm and back.")
    d.step("Wire it", "Motor, switch and supply go to the board in its box. The switch sits in the supply of the motor.", ["board", "box", "knob", "supply", "wires", "reed"], ["soldering iron", "multimeter"], 30, "The multimeter shows an open circuit when the magnet is away.")
    d.step("Put the guard on and shake", "Hook the guard into its hinge, put four closed jars into the pockets and turn the knob up slowly.", ["lid", "jar", "lids"], [], 5, "The machine stays where it is at full speed.")
    d.say("The torque curve of the motor is a guess. Measure at which speed it stalls before you trust the drive.")
    d.say("Nobody has heard this machine yet: measure the noise in the first run.")
