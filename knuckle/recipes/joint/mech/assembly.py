"""What is in the joint: one row per node of assembly.glb, with role, material, print advice, explode layer and assembly order."""
from __future__ import annotations
import math
import numpy as np
from . import hardware as H
from .shapes import pin_angles, main_screw, cyc_z, pol

Z = [0.0, 0.0, 1.0]
UP = lambda x, y, z: {"up": [x, y, z]}
SOLID = dict(infill="solid", walls=5, layer_height=0.16)
BODY = dict(infill="25%", walls=4, layer_height=0.2)
STRONG = dict(infill="60%", walls=6, layer_height=0.2)


def T(x=0.0, y=0.0, z=0.0, rz=0.0, flip=False):
    c, s = math.cos(rz), math.sin(rz)
    m = np.eye(4); m[:2, :2] = [[c, -s], [s, c]]
    if flip:
        m = m @ np.diag([1, -1, -1, 1.0])
    m[:3, 3] = x, y, z
    return m


def rows(g, dp, elec=None, modules=None):
    """List of dicts: builder, id, name, kind, role, index, qty, material, library_id, transform, print, rig (True = test rig, not part of the joint)."""
    R = []; mg, mh = dp["material_gears"], dp["material_housing"]
    planetary = g["kind"] == "planetary"

    def add(b, name, kind="printed", role="fixed", index=0, qty=1, mat="", lib="", t=None, pr=None, rig=False, pid=None, note="", builder=None, pressed=(), one=None):
        R.append(dict(builder=builder or b, id=pid or f"part:{b}", name=name, kind=kind, role=role, index=index, qty=qty, material=mat, library_id=lib, transform=t if t is not None else np.eye(4),
                      print=pr or {}, rig=rig, note=note, pressed=list(pressed), one=one))
    pr = lambda up, base, **k: {"orientation": UP(*up), "supports": False, **base, **k}
    add("rear_cap", "Rear cap", mat=mh, pr=pr((0, 0, 1), BODY), note="Back slice. Rear face on the bed.")
    if g["hr"]:
        add("mount", "Motor mount", mat=mh, pr=pr((0, 0, -1), BODY), note="An open frame: it holds the heat ring and the circuit carrier. The motor touches only metal. Front face on the bed.")
        add("heat_ring", "Aluminium heat ring", "bought", lib="heat-ring", mat="aluminium", note=f"The motor bolts to this {g['hr']:g} mm slice, which spreads the heat into the air of the side vents and shows as the bright line in the stack. Cut it by hand from the 1:1 drawing or order it from the DXF.")
        add("wire_grommet", "Wire sleeve", mat=mh, pr=pr((0, 0, -1), SOLID, brim=2), note="Keeps the motor leads off the metal edge. Flange on the bed.")
    else:
        add("mount", "Motor mount", mat=mh, pr=pr((0, 0, -1), BODY), note="Holds the motor and the circuit carrier. Motor face on the bed.")
    add("housing", "Motor housing", mat=mh, pr=pr((0, 0, -1), BODY), note="Vented wall around the motor, with the seat of the rear bearing. Front face on the bed.")
    if planetary:
        add("ring_rear", "Ring gear, rear half", mat=mg, pr=pr((0, 0, -1), SOLID), note="The ring is split at the middle, so that it can close around the planets from both sides.")
        add("ring_front", "Ring gear, front half", mat=mg, pr=pr((0, 0, 1), SOLID), note="Not the same part as the rear half.")
        add("sun", "Sun gear with motor flange", role="motor", mat=mg, pr=pr((0, 0, 1), SOLID, brim=3), note="Bolts to the motor bell, flange on the bed.")
        phi0 = math.pi - math.pi / g["zp"]
        for k in range(g["n"]):
            f = 2 * math.pi * k / g["n"]; t = T(g["C"] * math.cos(f), g["C"] * math.sin(f), 0, f * (1 + g["zs"] / g["zp"]) + phi0)
            add("planet", f"Planet gear {k + 1}", role="planet", index=k, mat=mg, t=t, pid=f"part:planet_{k + 1}", pr=pr((0, 0, 1), SOLID))
            add("planet_bearings", f"Planet bearings {k + 1}", "bought", "planet", k, 2, lib=g["pb_id"], t=T(*t[:2, 3]), pid=f"part:planet_bearings_{k + 1}")
        hubpr = pr((0, 0, -1), STRONG, supports="build_plate" if g["cone_support"] else False)
        add("planet_carrier", "Planet carrier and output hub", role="output", mat=mg, pr=hubpr, note="Front plate, webs and output in one piece. Output face on the bed; the cone under the plate prints without support.")
        add("planet_carrier_rear", "Planet carrier, rear plate", role="output", mat=mg, pr=pr((0, 0, -1), STRONG), note="Runs in the rear bearing, which nests around the cone of the motor bell.")
        add("output_pins", "Planet pins", "fastener", "output", qty=g["n"], lib=g["pin_name"], pressed=("planet_carrier", "planet_carrier_rear"))
        add("screws_carrier", "Carrier screws M3x10 countersunk", "fastener", "output", qty=g["n"], lib="M3x10-csk")
        add("inserts_carrier", "Carrier inserts M3", "fastener", "output", qty=g["n"], lib="M3-insert", pressed=("planet_carrier",))
        hub = "planet_carrier"
    else:
        add("ring", "Cycloid ring", mat=mg, pr=pr((0, 0, -1), SOLID), note="Twelve half-round lobes printed into the wall.")
        add("eccentric_shaft", "Eccentric shaft with motor flange", role="motor", mat=mg, pr=pr((0, 0, 1), SOLID, brim=3), note="Bolts to the motor bell. A 4 mm steel pin runs up its middle.")
        add("eccentric_sleeve", "Second eccentric", role="motor", mat=mg, pr=pr((0, 0, 1), SOLID, brim=3), note="Slides over the flats of the shaft once the first disc is on.")
        q = cyc_z(g)["d"]
        same = g["disc2_turn"] is not None
        for k, t in enumerate((T(g["E"], 0, q[0][0]), T(-g["E"], 0, q[1][1], math.radians(g["disc2_turn"] or 0.0), True))):
            add("disc", f"Cycloid disc {k + 1}", role="disc", index=k, mat=mg, t=t, pid=f"part:disc_{k + 1}", pr=pr((0, 0, 1), SOLID), builder="disc" if same or k == 0 else "disc_b",
                note="Both discs are the same part. The second goes in turned half a turn and flipped." if same else "The two discs are different parts: their lobes are half a lobe apart. Do not mix them up.")
            add("disc_bearing", f"Eccentric bearing {k + 1}", "bought", "disc", k, lib=g["eb_id"], t=t, pid=f"part:disc_bearing_{k + 1}")
        add("pin_plate_front", "Output pin plate and hub", role="output", mat=mg, pr=pr((0, 0, -1), STRONG, supports="build_plate" if g["cone_support"] else False), note="Output face on the bed.")
        add("pin_plate_rear", "Output pin plate, rear", role="output", mat=mg, pr=pr((0, 0, -1), STRONG))
        add("output_pins", "Output pins", "fastener", "output", qty=g["n"], lib=g["pin_name"], pressed=("pin_plate_front", "pin_plate_rear"))
        add("rollers", "Output rollers", "bought", "output", qty=2 * g["n"], lib=g["rb_id"])
        add("roller_spacers_short", "Short roller spacers", role="output", qty=2 * g["n"], mat=mg, pr=pr((0, 0, 1), SOLID, brim=2), one="spacer_short_one", note="Tubes with a 0.85 mm wall: two outlines. The STL holds one piece.")
        add("roller_spacers_long", "Long roller spacers", role="output", qty=g["n"], mat=mg, pr=pr((0, 0, 1), SOLID, brim=2), one="spacer_long_one", note="Between the discs. The STL holds one piece.")
        add("shaft_spine", "Steel spine", "fastener", "motor", lib="4x20", pressed=("eccentric_shaft",))
        add("bearing_nose", "Nose bearing", "bought", "output", lib=g["fb_id"])
        add("nose_spacer", "Nose spacer", role="motor", mat=mg, pr=pr((0, 0, 1), SOLID, brim=2))
        hub = "pin_plate_front"
    add("sensor_gear", "Output sensor gear", role="output", mat=mg, pr=pr((0, 0, 1), SOLID), note="Glued on the cone of the output hub; three ribs carry the torque." if g["cone_support"] else "Slides on the cone of the output hub. Three ribs carry the torque and the bearing shim holds it down: no glue, so it swaps in a minute.")
    add("pinion", "Output sensor pinion", role="encoder_gear", mat=mg, t=T(g["ax"], 0, 0, math.pi - math.pi / g["e_zp"]), pr=pr((0, 0, 1), SOLID, brim=2), note="Carries the second magnet.")
    add("front_housing", "Front housing", mat=mh, pr=pr((0, 0, -1), BODY), note="Seat of the front bearing, pinion bearing and output sensor. Front face on the bed.")
    add("face_plate", "Face plate", mat=mh, pr=pr((0, 0, -1), BODY), note="Front slice with a degree scale. Take it off to reach the output sensor; the gears stay closed.")
    add("hub_cap", "Hub plug", role="output", mat=mh, pr=pr((0, 0, -1), BODY), note="Pull it out to reach the screws between gearbox and motor.")
    add("preload_shim", "Bearing shim", role="output", mat=mh, pr=pr((0, 0, 1), SOLID), note="Print a few thicknesses. Fit the thickest that still turns freely.")
    add("magnet_cup", "Magnet cup", role="motor", mat=mh, pr=pr((0, 0, -1), SOLID, brim=3), note="Centres the motor magnet and sets the sensor gap. Reprint this 1 g part when the sensor board has been measured.")
    # bought
    add("motor_stator", "Motor", "bought", lib=dp["motor"], pid="part:motor", note="Stator side. The turning bell is a separate node.")
    add("motor_bell", "Motor bell", "bought", "motor", lib="comes-with-motor", note="Part of the motor; not a separate purchase. Its mass is counted in the motor.")
    add("motor_leads", "Motor phase leads", "wire", qty=3)
    add("magnet_motor", "Motor magnet", "bought", "motor", lib="magnet"); add("magnet_output", "Output magnet", "bought", "encoder_gear", lib="magnet", t=T(g["ax"], 0, 0))
    add("bearing_rear", "Rear bearing", "bought", "fixed", lib=g["ob_id"]); add("bearing_front", "Front bearing", "bought", "fixed", lib=g["ob_id"])
    add("bearing_pinion", "Pinion bearing", "bought", "fixed", lib="6800-2RS")
    add("sensor_board", "Output angle sensor board", "bought", lib="as5600-adafruit", pid="part:output_sensor"); add("sensor_cable", "Output sensor leads", "wire", qty=4)
    # fasteners
    L, _ = main_screw(g); n = lambda k: len(g[k])
    add("ring_dowels", "Ring dowels", "fastener", qty=2, lib="3x20", pressed=("ring_rear", "ring_front", "ring", "front_housing"))
    add("screws_motor", f"Motor screws M3x{g['L_motor']}", "fastener", qty=g["stator_h"]["n"], lib=f"M3x{g['L_motor']}", note="Never longer: a longer screw reaches the windings.")
    add("screws_rotor", "Rotor screws M3x6 countersunk", "fastener", "motor", qty=g["rotor_h"]["n"], lib="M3x6-csk", note=f"{6 - g['fl']:g} mm of thread in the bell. Never longer.")
    add("screws_mount", "Mount screws M3x8", "fastener", qty=n("a_mount"), lib="M3x8"); add("screws_main", f"Main screws M3x{L}", "fastener", qty=n("a_main"), lib=f"M3x{L}")
    add("screws_face", "Face plate screws M3x8", "fastener", qty=n("a_face"), lib="M3x8"); add("screws_cap", "Rear cap screws M3x8", "fastener", qty=n("a_post"), lib="M3x8")
    add("screws_sensor", "Sensor screws M2x5", "fastener", qty=4, lib="M2x5"); add("standoffs", "Standoffs M3x10", "fastener", qty=n("a_post"), lib="standoff-M3x10-MF")
    add("inserts_mount", "Mount inserts M3", "fastener", qty=4, lib="M3-insert", pressed=("mount",)); add("inserts_housing", "Housing inserts M3", "fastener", qty=12, lib="M3-insert", pressed=("housing",))
    add("inserts_front", "Front housing inserts M3", "fastener", qty=7, lib="M3-insert", pressed=("front_housing",)); add("inserts_sensor", "Sensor inserts M2", "fastener", qty=4, lib="M2-insert", pressed=("front_housing",))
    add("inserts_output", "Output inserts M3", "fastener", "output", qty=g["n_obc"], lib="M3-insert", pressed=(hub,))
    # test rig
    add("test_arm", "Test arm", role="output", mat=mh, pr=pr((0, 0, -1), dict(infill="25%", walls=4, layer_height=0.2)), rig=True, note="Not part of the joint. Front face on the bed.")
    add("payload_cup", "Payload cup", role="output", mat=mh, pr=pr((0, 0, 1), BODY), rig=True, note="Fill with nuts or washers on a kitchen scale until arm-end parts weigh the payload.")
    add("payload_lid", "Payload lid", role="output", mat=mh, pr=pr((0, 0, 1), BODY), rig=True)
    add("screws_arm", "Arm screws M3x14", "fastener", "output", qty=g["n_obc"], lib="M3x14", rig=True); add("screws_payload", "Payload screws M3x10 and M3x8", "fastener", "output", qty=6, lib="M3x10", rig=True)
    add("inserts_payload", "Payload inserts M3", "fastener", "output", qty=6, lib="M3-insert", rig=True, pressed=("payload_cup",))
    add("bench_stand", "Bench cradle", mat=mh, pr=pr((0, 1, 0), BODY), rig=True, note="Clamp it at the edge of the table so the arm can swing full circles.")
    add("screws_stand", "Cradle screws M3x20", "fastener", qty=4, lib="M3x20", rig=True)
    return R


def module_matrix(m, g):
    """Placement of a plug-in module (frame of knuckle/recipes/joint/elec/parts.py: component side +z)."""
    a = math.radians(m["rot_deg"])
    if m["side"] == "rear":
        M = T(0, 0, 0, -a) @ np.diag([-1, 1, -1, 1.0]); z = g["z_board0"]
    else:
        M = T(0, 0, 0, a); z = g["z_board1"]
    M[:3, 3] = m["x"], m["y"], z
    return M


def openings(mods, lib, g):
    """Holes the plugs need: rear face for power and CAN, wall for USB."""
    cap, wall = [], []
    for m in mods:
        d = lib.get(m["library_id"])
        if not d or m["side"] != "rear":
            continue
        w, l, h = d["size_mm"]
        if d["role"] == "power_in":
            cap.append(dict(id=m["id"], x=m["x"], y=m["y"], rot=-m["rot_deg"], w=w + 1.2, h=l + 1.2))
        elif d["role"] == "can_out":
            cap.append(dict(id=m["id"], x=m["x"], y=m["y"], rot=-m["rot_deg"], w=w + 1.2, h=l + 1.2))
        elif d["role"] == "mcu":
            a = math.pi / 2 - math.radians(m["rot_deg"]); u = (math.cos(a), math.sin(a)); s = m["x"] * u[0] + m["y"] * u[1]
            ow, oh = d["usb"]["opening_mm"]
            wall.append(dict(id=m["id"], dx=m["x"] - s * u[0], dy=m["y"] - s * u[1], z=g["z_board0"] - 1.2 - 1.2 - 1.62, a=a, w=ow + 1.0, h=oh, reach=s + l / 2 + d["usb"]["overhang_mm"]))
    return cap, wall


# Order of the exploded view along the axis: parts of one tuple travel together.
def explode_layers(g):
    p = g["kind"] == "planetary"
    gears = [("ring_rear",), ("screws_carrier",), ("planet_carrier_rear",), ("sun", "screws_rotor"), ("planet", "planet_bearings", "output_pins"), ("ring_front", "ring_dowels"),
             ("planet_carrier", "inserts_carrier", "inserts_output")] if p else \
        [("eccentric_shaft", "screws_rotor", "shaft_spine"), ("pin_plate_rear", "output_pins"), ("disc:0", "disc_bearing:0"), ("eccentric_sleeve",), ("disc:1", "disc_bearing:1"),
         ("rollers", "roller_spacers_short", "roller_spacers_long"), ("ring", "ring_dowels"), ("nose_spacer", "bearing_nose"), ("pin_plate_front", "inserts_output")]
    return [("screws_cap",), ("rear_cap",), ("standoffs",), ("modules_rear",), ("carrier",), ("modules_front",), ("screws_mount",), ("screws_motor",), ("magnet_motor", "magnet_cup"), ("mount", "inserts_mount"), ("heat_ring",), ("wire_grommet",),
            ("motor_stator", "motor_leads", "motor_bell"), ("housing", "inserts_housing"), ("bearing_rear",)] + gears + \
           [("sensor_gear",), ("preload_shim",), ("bearing_front",), ("pinion", "bearing_pinion", "magnet_output"), ("front_housing", "inserts_front", "inserts_sensor"), ("sensor_board", "sensor_cable"),
            ("screws_sensor", "screws_main"), ("face_plate",), ("screws_face",), ("hub_cap",)]


def order(g, mods):
    """The assembly order the parts were designed for. Every part goes in exactly once; `needs` names what must already be there."""
    p = g["kind"] == "planetary"
    q = lambda *a: [f"part:{x}" for x in a]
    S = []

    def st(title, parts, note, tools=(), needs=(), minutes=None):
        d = dict(step=len(S) + 1, title=title, parts=parts, note=note, tools=list(tools), needs=list(needs))
        if minutes:
            d["minutes"] = minutes
        S.append(d)
    k25, k20, k15 = "2.5 mm hex key", "2 mm hex key", "1.5 mm hex key"
    hub = "planet_carrier" if p else "pin_plate_front"
    if g["hr"]:
        st("Motor on the heat ring", q("heat_ring", "wire_grommet", "motor", "motor_bell", "motor_leads", "screws_motor"),
           "Break every edge of the aluminium with a file first. Push the printed sleeve into its slot from the motor side and lead the three phase wires through it. Spread a thin film of thermal paste where the motor sits. "
           f"Leave the four motor screws a quarter turn loose: the gears will centre the motor later. Use M3x{g['L_motor']} and never longer, or the screws reach the windings.", ["file", k25])
        st("Heat ring on the mount", q("mount", "inserts_mount"), "Melt the four inserts into the posts and let them cool. Lay the heat ring with the motor on the mount; the sleeve drops into its seat.", ["soldering iron"], needs=q("heat_ring"))
    else:
        st("Motor on the mount", q("mount", "inserts_mount", "motor", "motor_bell", "motor_leads", "screws_motor"),
           "Melt the four inserts into the mount first and let them cool. Lead the three phase wires through their slot. Leave the four motor screws a quarter turn loose: the gears will centre the motor later. "
           f"Use M3x{g['L_motor']} and never longer, or the screws reach the windings.", ["soldering iron", k25])
    st("Motor magnet", q("magnet_cup", "magnet_motor"), "Glue the magnet into its cup, then the cup onto the rear shaft end. Spin the bell: the cup must not touch the stator.", ["epoxy"])
    st("Motor housing and rear bearing", q("housing", "inserts_housing", "screws_mount", "bearing_rear"),
       "Twelve inserts: six in the front face, four in the back, two in the block at the bottom. Set the housing over the motor" + ("" if g["hr"] else "; the step in the mount centres it") + ". Four screws from the rear. Then press the bearing into its seat from the front with your fingers.", ["soldering iron", k25])
    if p:
        n = g["n"]
        st("Bearings into the planets", q(*[f"planet_{k + 1}" for k in range(n)], *[f"planet_bearings_{k + 1}" for k in range(n)]), "One from each end. They stand 0.4 mm proud on purpose: that is what keeps the gears off the plates.")
        st("Sun and planets on the rear plate", q("sun", "screws_rotor", "planet_carrier_rear", "output_pins"),
           "Work on the bench. Drop the two countersunk screws into the sun flange, stand the sun up and put the rear plate over it. Set the planets around the sun from the side, then push the steel pins down through them into the plate. "
           + ("Herringbone teeth only go together sideways, so this has to happen before the ring goes on." if g["helix"] > 0 else "Turn each planet until its teeth drop between the sun's."), needs=q(*[f"planet_{k + 1}" for k in range(n)]))
        st("Close the planet carrier", q("planet_carrier", "inserts_carrier", "inserts_output", "screws_carrier"),
           "Nine inserts: three in the webs, six in the output face. Push the hub onto the three pins and pull it tight from the back with three countersunk screws. The planets must spin freely.", ["soldering iron", k20])
        st("Ring gear halves", q("ring_rear", "ring_front", "ring_dowels"),
           "Grease the teeth. The rear half goes on from the back and the front half from the front. " + ("Both turn a little as they slide on, like a coarse thread. " if g["helix"] > 0 else "") + "Then push the two steel dowels through both halves.", ["silicone or PTFE grease"])
    else:
        st("Eccentric shaft on the motor", q("eccentric_shaft", "shaft_spine", "screws_rotor"), "Press the steel pin into the shaft first. Two countersunk screws, M3x6 and never longer.", [k20])
        st("Rear pin plate", q("pin_plate_rear", "output_pins"), "Press the pins into the plate, then set the plate over the shaft and into the rear bearing.")
        st("Ring", q("ring", "ring_dowels"), "Set the ring on the motor housing and push in the two dowels. Grease the lobes.", ["silicone or PTFE grease"])
        st("First disc", q("disc_1", "disc_bearing_1"), "Bearing into the disc, then the disc over the shaft with its bearing lip towards the motor.")
        st("Second eccentric and second disc", q("eccentric_sleeve", "disc_2", "disc_bearing_2", "rollers", "roller_spacers_short", "roller_spacers_long"),
           "Put a short spacer and a roller on every pin, then a long spacer. Slide the second eccentric onto the flats so that it points away from the first one. "
           + ("The second disc is the same part as the first: turn it half a turn and flip it." if g["disc2_turn"] is not None else "The second disc is a different part from the first: its mark faces you.") + " Finish every pin with a roller and a short spacer.")
        st("Front pin plate", q("nose_spacer", "bearing_nose", "pin_plate_front", "inserts_output"), "Six inserts into the output face. Nose bearing into the plate, spacer on the steel pin, then the plate onto all the pins.", ["soldering iron"])
    st("Sensor gear and shim", q("sensor_gear", "preload_shim"), ("Glue the sensor gear onto the cone of the hub, ribs in the notches. Lay the shim on the shoulder." if g["cone_support"] else
       "Slide the sensor gear onto the cone of the hub, ribs in the notches. Lay the shim on the shoulder: it also holds the gear, so no glue."), ["epoxy"] if g["cone_support"] else [], needs=q(hub))
    st("Front housing", q("front_housing", "inserts_front", "inserts_sensor", "bearing_front", "bearing_pinion", "pinion", "magnet_output"),
       "Seven M3 and four M2 inserts. Press both bearings in from the back. Glue the second magnet into the pinion and push the pinion into its bearing, also from the back. "
       "Slide the housing over the hub until the dowels find their holes and the small gears mesh. If you can feel the hub move along its axis, fit a thicker shim.", ["soldering iron", "epoxy"], needs=q("sensor_gear", "preload_shim"))
    if p:
        st("Gearbox onto the motor", q("screws_main"),
           "Lower the closed gearbox onto the motor housing. Turn the motor bell through the vents until the two sun screws find their threads. Reach them through the hollow hub with the long 2 mm key, one at a time: turn the output until a gap between two planets lines up. "
           "Fit the six long screws. Now spin the motor by hand and tighten the four motor screws from the rear while it turns: the gears have centred it.", [k20, k25], needs=q("housing", "front_housing", "sun"), minutes=15)
    else:
        st("Six long screws", q("screws_main"), "Tighten in a star pattern. Then spin the motor by hand and tighten the four motor screws from the rear while it turns.", [k25], needs=q("housing", "front_housing"), minutes=10)
    st("Output angle sensor", ["part:output_sensor", *q("screws_sensor", "sensor_cable")],
       "Solder four thin insulated wires to VIN, GND, SCL and SDA. Feed them down the duct into the electronics bay. Board chip side down over the magnet, four small screws.", ["soldering iron", k15], needs=q("pinion"))
    st("Face plate and hub plug", q("face_plate", "screws_face", "hub_cap"), "Five screws. Push the plug into the hub. Zero on the scale is where the arm hangs straight down.", [k25], needs=["part:output_sensor"])
    for x in mods:                                                  # on the bench, one board at a time; the wires follow from the wire sheet
        st("", [x["id"]], "")
        S[-1].pop("title"); S[-1].pop("note")
    st("Circuit carrier", ["part:carrier"], "Test the wired carrier on the bench first. Then lay it on its four posts, angle sensor towards the motor magnet, and lead the motor wires through their holes.", needs=q("magnet_motor"))
    st("Standoffs", q("standoffs"), "Screw them through the carrier into the posts, finger tight plus a quarter turn. They hold the electronics, so you can test with the cap off.", ["5.5 mm spanner"], needs=["part:carrier"])
    st("Rear cap", q("rear_cap", "screws_cap"), "USB, power and CAN each have their own opening. Four screws.", [k25], needs=q("standoffs"))
    st("Test rig", q("bench_stand", "screws_stand", "test_arm", "screws_arm", "payload_cup", "inserts_payload", "payload_lid", "screws_payload"),
       "Clamp the cradle at the edge of the table with the output over the edge, so the arm can swing full circles. Fill the cup with nuts or washers until cup, lid and filling weigh the payload.", [k25, "two clamps", "kitchen scale"], needs=q("face_plate"))
    return S
