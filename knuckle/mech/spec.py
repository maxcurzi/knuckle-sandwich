"""Geometry solver: DesignPoint + requirements + library -> every dimension of the joint, as one flat dictionary `g`.

Pure Python, a few milliseconds. The layout stage writes it (layout/stack.json), the mechanics stage builds from it, so there is one source.
All lengths in mm, z = 0 at the rear face, output at +z, x = 0 deg. Angles in degrees unless the name says _rad.
"""
from __future__ import annotations
import math
from fractions import Fraction
from . import hardware as H, profiles as P

# key -> (default, unit, title, note). None = worked out from the design point.
PARAMS = {
    "housing.od_mm": (None, "mm", "Housing outside diameter", "Worked out from the ring gear, the screws and the circuit carrier unless you set it."),
    "housing.wall_mm": (2.8, "mm", "Rear cap wall", "Wall of the electronics bay."),
    "housing.groove_mm": (0.8, "mm", "Layer groove", "Chamfer on both sides of every joint line. It hides elephant's foot and makes the layers readable."),
    "mount.heat_ring_mm": (2.0, "mm", "Aluminium heat ring thickness", "A flat aluminium slice between motor and mount. Plastic hardly spreads heat: at the continuous torque the ring keeps the mount roughly 12 K cooler (docs/reports/thermal_table.md, estimate). 0 leaves it out: the motor then bolts to plastic, which is too hot for PETG."),
    "housing.vent_mm": (5.0, "mm", "Motor vent slot width", "Upright slots around the motor. Wider lets more air through, up to about 6 mm bridges cleanly."),
    "bay.rear_height_mm": (14.5, "mm", "Free height behind the circuit carrier", "The XT30 plug (16 mm) passes through the rear cap; everything else must be lower than this."),
    "bay.front_height_mm": (5.0, "mm", "Free height in front of the circuit carrier", "Holds the motor angle sensor and the motor screw heads."),
    "board.radius_mm": (41.0, "mm", "Circuit carrier radius", ""),
    "board.thickness_mm": (3.0, "mm", "Circuit carrier thickness", ""),
    "fit.hole_comp_mm": (None, "mm", "Hole compensation", "Added to the diameter of small holes, because they print too small. Default from library/hardware.json. Read it off the coupon."),
    "fit.bearing_seat_mm": (0.10, "mm", "Bearing seat allowance", "Added to the diameter of bearing seats. Read it off the coupon."),
    "fit.running_gap_mm": (0.4, "mm", "Running gap", "Axial gap between parts that turn past each other."),
    "encoder.air_gap_mm": (1.0, "mm", "Sensor air gap", "Magnet face to chip face, both encoders. 0.5 to 2 mm works."),
    "encoder.motor_chip_height_mm": (None, "mm", "Motor sensor chip height", "MEASURE ME: chip face above the front of the circuit carrier. Unless you set it, it is what puts the magnet flat on the shaft end. If the real board is lower, only the 1 g magnet cup changes."),
    "encoder.out_ratio": (None, "", "Output sensor gear ratio", "Pinion turns per output turn. Must share no factor with the gear ratio, or the angle at power-up is ambiguous."),
    "encoder.out_chip_height_mm": (1.6, "mm", "Output sensor chip height", "MEASURE ME: chip face above its circuit board."),
    "magnet.rear_shaft_mm": (None, "mm", "Motor rear shaft diameter", "MEASURE ME: the library says 4 mm, the maker's drawing scales to about 5 mm. Only the magnet cup changes."),
    "carrier.rear_plate_mm": (4.0, "mm", "Rear plate thickness", "Holds the rear ends of the planet pins or output pins."),
    "carrier.front_plate_mm": (4.5, "mm", "Front plate thickness", "Holds the front ends of the pins and carries the front bearing."),
    "output.bolt_circle_mm": (30.0, "mm", "Output bolt circle", "Six M3 inserts in the output face."),
    "output.preload_shim_mm": (0.4, "mm", "Bearing shim", "Printed ring that takes up axial play. Print 0.2, 0.4 and 0.6 and fit the thickest that still turns freely."),
    "gears.root_fillet_mm": (0.25, "mm", "Tooth root radius", ""),
    "rig.arm_thickness_mm": (8.0, "mm", "Test arm thickness", ""),
    "rig.ballast_density_g_cm3": (4.5, "g/cm3", "Ballast density", "Loose steel nuts or washers in the payload cup, estimate."),
    "rig.arm_print_fill": (0.55, "", "Test arm fill", "Share of the solid volume that is plastic, estimate."),
}


class G(dict):
    """Flat dictionary with attribute access. `reads` collects the keys a builder touches, which is what the part cache keys on."""
    reads: set | None = None

    def __getattr__(self, k):
        if k.startswith("__"):
            raise AttributeError(k)
        if self.reads is not None:
            self.reads.add(k)
        return self[k]


def role_bearing(dp, lib, words, default):
    for k, v in dp["bearings"].items():
        if any(w in k.lower() for w in words):
            return v
    return default if default in lib else None


def pick_pin(d, lo, hi):
    """Longest steel pin on file with lo <= length <= hi."""
    ok = [l for l in H.PIN_LENGTHS.get(float(d), ()) if lo - 1e-6 <= l <= hi + 1e-6]
    if not ok:
        raise ValueError(f"no {d:g} mm steel pin between {lo:.1f} and {hi:.1f} mm long: change the gear width or the plate thickness")
    return f"{d:g}x{max(ok)}"


def place_magnet(g, chip):
    """Motor magnet over its sensor: chip = chip face above the front of the circuit carrier. The magnet cup takes up the difference."""
    end = g["z_mount1"] - g["mech"]["rear_shaft_mm"]                # rear end of the motor shaft
    z0 = g["z_board1"] + chip + g["air"]; web = end - g["mag"]["h"] - z0
    if web < 0.5:                                                   # too thin to print: magnet flat on the shaft, the gap takes what is left
        z0, web = end - g["mag"]["h"], 0.0
    g.update(z_mag0=round(z0, 4), cup_web=round(web, 4), chip_h=chip, motor_gap=round(z0 - g["z_board1"] - chip, 4))


def solve(dp: dict, req: dict, param, libs=None) -> G:
    """param(key, default) is ctx.param. Raises ValueError in plain words when the parts cannot be generated."""
    motors, bearings, hw, modules = libs or (H.lib("motors"), H.lib("bearings"), H.lib("hardware"), H.lib("modules"))
    p = {}
    for k, (d, *_rest) in PARAMS.items():
        v = param(k, None)
        p[k] = d if v is None else v
    M = motors[dp["motor"]]; mech = M["mech"]
    if not mech["stator_holes"] or not mech["rotor_holes"]:
        raise ValueError(f"{M['name']}: the hole pattern is not published, so its parts cannot be drawn. Measure it and add it to library/motors.json.")
    if mech["rear_shaft_mm"] <= 0:
        raise ValueError(f"{M['name']}: no rear shaft end to carry the sensor magnet.")
    shape = H.motor_shape(dp["motor"], mech)
    red = dp["reducer"]; planetary = dp["reducer_type"] == "planetary"
    comp = p["fit.hole_comp_mm"] if p["fit.hole_comp_mm"] is not None else hw["print"]["hole_undersize_mm"]
    seat = p["fit.bearing_seat_mm"]; gap = p["fit.running_gap_mm"]
    s3, i3, s2, i2 = hw["screws"]["M3"], hw["inserts"]["M3"], hw["screws"]["M2"], hw["inserts"]["M2"]
    g = G(kind=dp["reducer_type"], comp=comp, seat=seat, gap=gap, motor=dp["motor"], groove=p["housing.groove_mm"], vent=p["housing.vent_mm"],
          r_m3=s3["clear"] / 2, r_m2=s2["clear"] / 2, r_ins3=(i3["hole"] + comp) / 2, d_ins3=i3["len"] + 1.0, r_ins2=(i2["hole"] + comp) / 2, d_ins2=i2["len"] + 1.0,
          ins3=i3, ins2=i2, head3=s3, head2=s2, csk3=H.EXTRA["M3-csk"], air=p["encoder.air_gap_mm"])

    # ---------------------------------------------------------------- reducer
    clr = float(red.get("clearance_mm", 0.05))
    g["flank"] = clr
    if planetary:
        zs, zp, zr, n, m = int(red["zs"]), int(red["zp"]), int(red["zr"]), int(red["n_planets"]), float(red["module"])
        if zs + 2 * zp != zr:
            raise ValueError(f"sun {zs}, planet {zp} and ring {zr} teeth do not share one centre distance (ring must be sun + 2 x planet)")
        g.update(zs=zs, zp=zp, zr=zr, n=n, m=m, pa=float(red["pa_deg"]), helix=float(red["helix_deg"]), face=float(red["face_mm"]), C=(zs + zp) * m / 2,
                 fillet=p["gears.root_fillet_mm"] * m, ratio=1 + zr / zs, sign=1)
        r_in = zr * m / 2 + 1.25 * m                                # ring root
        pb = bearings[role_bearing(dp, bearings, ("planet",), "MR105-2RS")]; g.update(pb=pb, pb_id=role_bearing(dp, bearings, ("planet",), "MR105-2RS"))
        pin_d, pin_R, face = float(pb["id"]), g["C"], g["face"]
        if pb["od"] / 2 + 1.5 > zp * m / 2 - 1.25 * m:
            raise ValueError("planet bearing leaves less than 1.5 mm of plastic under the planet teeth")
        span = face + 2 * gap                                       # between the plates; the pin reaches 2.5 mm into the front one
        g["pin_name"] = pick_pin(pin_d, 2.5 + span + 2.2, 2.5 + span + p["carrier.rear_plate_mm"])
    else:
        R, N, Rr, E = float(red["R_mm"]), int(red["N"]), float(red["Rr_mm"]), float(red["E_mm"])
        nd, t, npin, pin_d, pin_R = int(red["n_discs"]), float(red["disc_mm"]), int(red["n_pins"]), float(red["pin_d_mm"]), float(red["pin_R_mm"])
        if nd != 2:
            raise ValueError("only two-disc cycloidal stages are drawn (one disc shakes, three do not fit)")
        g.update(R=R, N=N, Rr=Rr, E=E, nd=nd, t=t, n=npin, ratio=float(N - 1), sign=-1)
        eid = role_bearing(dp, bearings, ("ecc", "cam", "disc"), "6802-2RS"); rid = role_bearing(dp, bearings, ("roller", "pin"), "MR84ZZ")
        eb, rb = bearings[eid], bearings[rid]
        g.update(eb=eb, eb_id=eid, rb=rb, rb_id=rid, fb=bearings["MR84ZZ"], fb_id="MR84ZZ", dgap=0.5)
        r_in = max(R + 0.1, R - Rr + 2 * E + 0.3)                   # wall behind the lobes: the disc tips swing out to R - Rr + 2 E
        t_min = max(eb["w"], rb["w"]) + 1.2                         # a 1 mm lip holds the eccentric bearing; spacers and washers between the bearings stay 0.8 mm thick
        if t < t_min - 1e-6:
            raise ValueError(f"discs of {t:g} mm are too thin: they must be 1.2 mm thicker than their bearings, so {t_min:g} mm with {eid} and {rid}")
        bore_min = 2 * (E + 4.72 + 0.9)                             # the second eccentric slides over a 9.2 mm shaft core and still needs 0.9 mm of wall
        if eb["id"] < bore_min - 1e-6:
            raise ValueError(f"eccentric bearing {eid} has a {eb['id']:g} mm bore, but an eccentricity of {E:g} mm needs at least {bore_min:.1f} mm to fit two eccentrics on one shaft")
        if abs(rb["id"] - pin_d) > 1e-6:
            raise ValueError(f"roller bearing {rid} has a {rb['id']} mm bore but the pins are {pin_d} mm")
        g["r_hole"] = rb["od"] / 2 + E + clr                        # disc hole for the output rollers
        face = 2 * t + g["dgap"]
        if E * N / R >= 1 or P.cycloid_min_convex_radius(R, E, N) <= Rr + clr:
            raise ValueError("this cycloid undercuts: lower the eccentricity or the lobe radius")
        ob_ = bearings[role_bearing(dp, bearings, ("output",), "61808-2RS")]
        blind = pin_R - pin_d / 2 > ob_["id"] / 2 + (ob_["od"] - ob_["id"]) * 0.15     # pins wholly outside the bearing race need their own floor
        rear_max = p["carrier.rear_plate_mm"] - (1.3 if blind else 0.05)
        g["pin_name"] = pick_pin(pin_d, face + 2 * gap + 5.0, face + 2 * gap + rear_max + 4.0)      # 3 to 4 mm of every pin sit in the front plate
        pin_rear = min(rear_max, int(g["pin_name"].split("x")[1]) - (face + 2 * gap) - 3.0)
        pin_deep = int(g["pin_name"].split("x")[1]) - (face + 2 * gap) - pin_rear + 0.15            # depth of the pin holes in the front plate
        # a disc is turned to put a lobe (or valley) opposite; if the pin holes do not map onto themselves the second disc is its own part
        half = 360.0 / (N - 1) / 2 if N % 2 else 0.0                # wanted turn of the profile when the disc centre is at 180 degrees
        pitch = 360.0 / (N - 1); want = (180.0 if N % 2 == 0 else half)
        g["disc2_turn"] = next((360.0 / npin * j for j in range(npin) if abs((360.0 / npin * j - want + pitch / 2) % pitch - pitch / 2) < 1e-6), None)
        g["disc2_phase"] = half
    if req.get("output_encoder", True) and abs(g["ratio"] - round(g["ratio"])) > 1e-6:
        raise ValueError(f"ratio {g['ratio']:g}: the motor must turn a whole number of times per output turn, or the firmware cannot work out the output angle at power-up. For a planetary the ring teeth must be a multiple of the sun teeth (12 / 30 / 72 or 12 / 24 / 60)")
    g.update(face=face, pin_d=pin_d, pin_R=pin_R, r_in=r_in, cap_openings=[], wall_openings=[], cone_support=False)

    # ---------------------------------------------------------------- radii shared by every layer
    r_board = p["board.radius_mm"]
    # The ring is clamped by M3 screws that must pass OUTSIDE its teeth: 2 mm of plastic each side, down to 1.55 mm if the diameter limit asks for it.
    fit = lambda w: math.ceil((r_in + 0.05 + 2 * (w + g["r_m3"]) + 0.15) * 4) / 4
    wall_scr = 2.0 if 2 * fit(2.0) <= req["od_max_mm"] else 1.55
    need_od = 2 * max(fit(wall_scr), r_board + 1.2 + p["housing.wall_mm"], mech["od_mm"] / 2 + 6 + 3)
    od = p["housing.od_mm"] or need_od
    Ro = od / 2
    if Ro < r_in + 0.05 + 2 * (1.5 + g["r_m3"]):
        raise ValueError(f"a {od:g} mm housing leaves no room for the main screws outside the ring teeth: it needs {2 * fit(1.55):g} mm")
    wall_scr = min(2.0, (Ro - r_in - 0.05 - 0.15) / 2 - g["r_m3"])
    g.update(wall_scr=wall_scr, od_need=2 * fit(1.55))
    r_bolt = Ro - wall_scr - g["r_m3"] - 0.05
    g.update(Ro=Ro, r_bolt=r_bolt, r_board=r_board, r_cap_in=Ro - p["housing.wall_mm"], wall=p["housing.wall_mm"], r_post=r_board - 4.0, post=4.0)
    ob_id = role_bearing(dp, bearings, ("output",), "61808-2RS"); ob = bearings[ob_id]
    r_i, r_o, wb = ob["id"] / 2, ob["od"] / 2, ob["w"]
    r_board = min(r_board, Ro - p["housing.wall_mm"] - 1.2)
    # plates that hold the pins: wide enough for 1.5 mm of plastic outside every pin
    r_pf = max(r_o + 0.2, pin_R + pin_d / 2 + 1.5); r_pr = max(r_o + 2.0, r_pf + 1.0)
    g.update(r_plate_f=r_pf, r_plate_r=r_pr, r_web=r_pf - 3.6)
    g.update(ob=ob, ob_id=ob_id, r_i=r_i, r_o=r_o, r_race_i=r_i + (r_o - r_i) * 0.30, r_race_o=r_o - (r_o - r_i) * 0.30)

    # ---------------------------------------------------------------- axial stack
    z = {}
    capt = 2.5
    z["cap"] = (0.0, capt)
    z["bay_rear"] = (capt, capt + p["bay.rear_height_mm"])
    z["board"] = (z["bay_rear"][1], z["bay_rear"][1] + p["board.thickness_mm"])
    enc = modules.get("mt6701-yyc", {}); enc_r = max(enc.get("size_mm", [22, 22])[:2]) / 2
    holes = sorted(mech["stator_holes"], key=lambda h: -h["bcd_mm"])
    clear_of_sensor = []
    for h in holes:
        a = [math.radians(h["angle0_deg"] + 360 / h["n"] * k) for k in range(h["n"])]
        d = min(max(abs(h["bcd_mm"] / 2 * math.cos(x)), abs(h["bcd_mm"] / 2 * math.sin(x))) for x in a) - s3["head_d"] / 2
        clear_of_sensor.append(d - enc_r)
    hs = holes[clear_of_sensor.index(max(clear_of_sensor))]
    front = p["bay.front_height_mm"]
    stack_m = mech["rear_shaft_mm"] + hw["magnet"]["h"] + p["encoder.air_gap_mm"]      # shaft end, magnet, air
    if max(clear_of_sensor) < 0.3:                                  # sensor board sits under the screw heads: give both room
        front = max(front, 1.2 + enc.get("size_mm", [22, 22, 3])[2] + s3["head_h"] - 1.4 + 0.6)
    chip = p["encoder.motor_chip_height_mm"] or round(front + 4.0 - stack_m, 3)
    z["bay_front"] = (z["board"][1], z["board"][1] + front)
    z["mount"] = (z["bay_front"][1], z["bay_front"][1] + 4.0)
    z_m = z["mount"][1]; z_bell = z_m + mech["body_h_mm"]
    # The heat ring takes the front part of the mount's own thickness, so it costs no length. The printed mount ends at z_mtop.
    hr = float(p["mount.heat_ring_mm"] or 0.0)
    if hr and not 1.0 <= hr <= 3.0:
        raise ValueError(f"a {hr:g} mm heat ring does not fit: use 1 to 3 mm of aluminium, or 0 to leave it out")
    sink = 0.0 if hr else 1.4                                       # the plastic plate takes sunk screw heads
    seat_t = hr if hr else 4.0 - sink                               # material under the motor screw heads
    L_motor = max((l for l in H.SCREW_LENGTHS["M3"] if 2.4 <= l - seat_t <= shape["base_t"] - 0.5), default=None)
    if L_motor is None:
        raise ValueError(f"no standard M3 screw reaches 2.4 to {shape['base_t'] - 0.5:g} mm into the motor through {seat_t:g} mm: change the heat ring thickness")
    g.update(hr=hr, sink=sink, L_motor=L_motor, z_mseat=round(z_m - seat_t, 4), z_mtop=round(z_m - hr, 4))
    z["motor"] = (z_m, z_bell)
    fl = 3.5                                                        # sun or eccentric flange: an M3x6 countersunk screw then keeps 0.5 mm away from the end of the 3 mm front plate of the bell
    brg0 = max(z_bell - H.bell_drop(shape, r_i) + 1.0, z_bell - H.bell_drop(shape, r_o - 1.5) + 0.8 + 1.5)
    tr, tf = p["carrier.rear_plate_mm"], p["carrier.front_plate_mm"]
    if not planetary:
        tf = max(tf, 5.0)                                           # 24 mm pins need the depth
    # The cone under the front bearing shoulder prints without support up to 58 degrees. It may only start narrowing once it is past the pins.
    ri_ = r_i + 0.9; depth = 2.6 if planetary else pin_deep
    room = r_pf - (pin_R + pin_d / 2 + (0.4 if planetary else 1.46))      # how far the cone may already have come in at the pin ends; 1.46 leaves 0.85 mm of plastic over the edge of a pin hole
    if not planetary and pin_R + pin_d / 2 + 0.1 > ri_:
        tf = max(tf, depth + 0.8)                                   # pins that reach outside the bearing shoulder end in solid plastic, never in the cone
    za = max(0.8, depth - room / ((r_pf - ri_) / (tf - 0.8)))
    if za > 0.8 + 1e-9 or (r_pf - ri_) / (tf - 0.8) > 1.6:
        za = max(0.8, depth - room / 1.6); need = za + (r_pf - ri_) / 1.6
        if need <= 7.0:
            tf = max(tf, math.ceil(need * 20) / 20)
        else:
            za = depth if planetary else depth + 0.6; tf = max(tf, za + (1.4 if planetary else 1.2)); g["cone_support"] = True      # 0.8 mm of plastic over the pin ends
    g["cone_from"] = za
    g["r_shoulder"] = ri_                                           # 0.9 mm of flat ledge for the bearing: two printed lines in the air, then the cone
    z["bearing_rear"] = (brg0, brg0 + wb)
    cr0 = brg0 + wb
    g0 = max(cr0 + tr + gap, z_bell + fl + gap)
    cr1 = g0 - gap
    g1 = g0 + face
    cf0 = g1 + gap
    z["rear_plate"] = (cr0, cr1); z["gears"] = (g0, g1)
    ring1 = g1 + 0.5
    # encoder gear, pinion bearing, sensor: the chain that sets how high the face plate is
    en0 = cf0 + 0.5; en1 = en0 + 3.0
    pk = en1 + gap                                                  # roof of the pinion pocket
    p6 = bearings["6800-2RS"]
    pb1 = pk + p6["w"]
    shaft1 = pb1 + 1.6
    pcb0 = shaft1 + g["air"] + p["encoder.out_chip_height_mm"]
    bf0 = cf0 + tf + p["output.preload_shim_mm"]; bf1 = bf0 + wb
    zf = max(pcb0, bf1 + 1.2)
    shift = zf - pcb0                                               # move sensor chain forward if the bearing sets the height
    shaft1 += shift
    zface = zf + 4.6
    zout = zface + gap
    z["front_plate"] = (cf0, cf0 + tf); z["bearing_front"] = (bf0, bf1)
    z["ring"] = (cr0, ring1); z["front_housing"] = (ring1, zf); z["face_plate"] = (zf, zface); z["output"] = (cf0, zout)
    g.update({f"z_{k}{i}": round(v[i], 4) for k, v in z.items() for i in (0, 1)})
    g.update(z_apex=(g0 + g1) / 2, z_rim=z["mount"][0] - 3.0, z_bell=z_bell, fl=fl, tr=tr, tf=tf, shim=p["output.preload_shim_mm"], z_out=round(zout, 4), length=round(zout, 4),
             z_en0=en0, z_en1=en1, z_pk=pk, z_pb1=pb1, z_shaft1=shaft1, z_pcb=zf, p6=p6)

    # pins, dowels, register between motor housing and ring
    Lp = int(g["pin_name"].split("x")[1])
    if planetary:
        g.update(z_pin0=cf0 + 2.5 - Lp, pin_front=2.55, z_dowel=g["z_apex"] - 7.5, r_sp0=r_in - 3.05, r_sp1=min(r_in - 0.05, r_bolt - g["r_m3"] - 1.6))
    else:
        g.update(pin_blind=blind, z_pin0=cr1 - pin_rear, pin_front=pin_deep if tf - pin_deep >= 0.8 else tf, z_dowel=ring1 - 14.0, r_sp0=max(34.2, r_o + 4), r_sp1=r_bolt - g["r_m3"] - 1.6, z_nose0=cf0 + 1.0)
        g["z_spine"] = g["z_nose0"] + g["fb"]["w"] + 0.3 - 20.0
        if g["z_pin0"] + Lp > cf0 + tf:
            raise ValueError("output pins are too long for the front plate")
    # ---------------------------------------------------------------- motor and its magnet
    rs = p["magnet.rear_shaft_mm"] or mech["rear_shaft_d_mm"]
    rot3 = [h for h in mech["rotor_holes"] if h["thread"] == "M3" and h["bcd_mm"] / 2 >= 8.5] or [h for h in mech["rotor_holes"] if h["thread"] == "M3"]
    hr = min(rot3, key=lambda h: h["bcd_mm"])
    mag = hw["magnet"]
    g.update(mech=mech, shape=shape, stator_h=hs, rotor_h=hr, r_flange=hr["bcd_mm"] / 2 + 3.5, mag=mag, rear_shaft=rs, harness_xy=None)
    place_magnet(g, chip)
    if mech["od_mm"] / 2 + 2.0 > Ro - 7.7:
        raise ValueError(f"{M['name']} is {mech['od_mm']} mm across and does not fit in a {od:g} mm housing")

    # ---------------------------------------------------------------- output side
    ro = p["output.bolt_circle_mm"] / 2
    g.update(r_obc=ro, n_obc=6, r_bore=min(10.4, ro - g["r_ins3"] - 2.0))
    if ro + g["r_ins3"] + 1.2 > r_i:
        raise ValueError(f"output bolt circle {2 * ro:g} mm does not fit in a {2 * r_i:g} mm bearing bore")
    # motor and pinion readings repeat together every 360 / tm degrees of output unless the pinion ratio shares no factor with tm
    tm = Fraction(g["ratio"]).limit_denominator(1000).numerator
    ge = int(p["encoder.out_ratio"] or next((e for e in (4, 3, 5) if math.gcd(e, tm) == 1), 4)); zpin = 15 if ge < 5 else 13       # 13 teeth at 25 degrees still have full roots
    g["abs_sep_deg"] = 360.0 / tm if math.gcd(ge, tm) == 1 else 0.0
    r_need = r_o + 1.9 + p6["od"] / 2
    zpin = max(zpin, math.ceil((2 * (g["r_plate_f"] + 1.4) + 2.5) / ge))      # teeth must clear the plate they are glued to
    zout_t = ge * zpin; ax = (zout_t + zpin) / 2.0
    if ax < r_need:
        zpin = math.ceil(2 * r_need / (ge + 1)); zout_t = ge * zpin; ax = (zout_t + zpin) / 2.0
    bw, bh = modules["as5600-adafruit"]["size_mm"][:2]
    lobe = max(ax + zpin / 2 + 1 + 1.1 + 1.8, ax + bh / 2 + 0.3 + 2.0, Ro)
    if zout_t / 2 + 1 + 0.6 > r_bolt - g["r_m3"] - 1.2:
        raise ValueError("the output sensor gear does not fit inside the screw circle")
    g.update(e_ratio=ge, e_zp=zpin, e_zo=zout_t, e_m=1.0, e_pa=25.0, ax=ax, lobe=math.ceil(lobe * 2) / 2, as_w=bw, as_h=bh, as_holes=modules["as5600-adafruit"]["mount_holes"],
             lobe_hw=bw / 2 + 0.3 + 1.6)
    # wire duct for the output sensor: 1.3 mm of plastic to the sensor pocket, centred in what is left between ring teeth and housing step
    rd = max(1.5, min(1.9, (Ro - 1.7 - r_in - 0.05 - 1.9) / 2)); duct_y = bw / 2 + 0.3 + 1.3 + rd; r_d = (max(r_in, Ro - 7.7) + (Ro - 1.7)) / 2
    g.update(r_duct=rd, duct=(math.sqrt(r_d ** 2 - duct_y ** 2), duct_y), a_duct=math.degrees(math.asin(duct_y / r_d)))
    g.update(r_cb=s3["head_d"] / 2 + 0.2, r_face=min(r_bolt, Ro - 6.0))
    g.update(a_main=[36, 90, 144, 216, 270, 324], a_face=[63, 117, 180, 243, 297], a_mount=[36, 144, 216, 324], a_dowel=[49.5, 229.5], a_post=[67.5, 157.5, 247.5, 337.5])      # off the four directions a board's USB socket can face (boards turn in 90 degree steps)
    g.update(wire_exit=(24.0, 24.0), foot_dx=8.0, foot_h=12.0, z_foot=[z_m + 6.6, ring1 + 6.5], stand_h=9.0)
    # ---------------------------------------------------------------- test rig (not part of the joint)
    L = req["arm_length_m"] * 1000
    need = max(req["payload_kg"], 0.02) * 1000
    g.update(arm_L=L, arm_t=p["rig.arm_thickness_mm"], payload_g=need, ballast=p["rig.ballast_density_g_cm3"], arm_fill=p["rig.arm_print_fill"])
    r_cup = 28.0
    h_cup = max(10.0, need / (math.pi * (r_cup / 10) ** 2 * g["ballast"]) * 10 + 2.0)
    g.update(r_cup=r_cup, h_cup=math.ceil(h_cup))
    g["params"] = {k: (v if v is not None else {"housing.od_mm": od, "fit.hole_comp_mm": comp, "magnet.rear_shaft_mm": rs, "encoder.out_ratio": ge, "encoder.motor_chip_height_mm": g["chip_h"]}[k]) for k, v in p.items()}
    return g


def layout_dict(g: G) -> dict:
    """The Layout contract, from the solved geometry."""
    zf = lambda a, b=None: (round(g[f"z_{a}0"], 3), round(g[f"z_{b or a}1"], 3))
    keep = []
    for a in g["a_post"]:
        x, y = g["r_post"] * math.cos(math.radians(a)), g["r_post"] * math.sin(math.radians(a))
        keep.append(dict(x=round(x, 3) + 0.0, y=round(y, 3) + 0.0, r=g["post"], hole=2 * g["r_m3"]))
    return dict(
        od_mm=2 * g["Ro"], length_mm=round(g["length"], 2),
        z={"rear_cap": zf("cap"), "bay_rear": zf("bay_rear"), "board": zf("board"), "bay_front": zf("bay_front"), "mount": zf("mount"), "motor": zf("motor"), **({"heat_ring": (round(g["z_mtop"], 3), round(g["z_mount1"], 3))} if g["hr"] else {}), "motor_magnet": (round(g["z_mag0"], 3), round(g["z_mag0"] + g["mag"]["h"], 3)),
           "bearing_rear": zf("bearing_rear"), "reducer": (round(g["z_ring0"], 3), round(g["z_ring1"], 3)), "gears": zf("gears"), "bearing_front": zf("bearing_front"),
           "front_housing": zf("front_housing"), "face_plate": zf("face_plate"), "output": (round(g["z_ring1"], 3), round(g["z_out"], 3))},
        board_radius_mm=g["r_board"], board_thickness_mm=round(g["z_board1"] - g["z_board0"], 3), board_keepouts=keep,
        board_front_height_mm=round(g["z_bay_front1"] - g["z_bay_front0"], 3), board_rear_height_mm=round(g["z_bay_rear1"] - g["z_bay_rear0"], 3),
        motor_wire_exit=g["wire_exit"], encoder_axis_mm=(0.0, 0.0),
        output_encoder=dict(x=round(g["ax"], 3), y=0.0, z=round(g["z_pcb"], 3), ratio=g["e_ratio"], sign=-1.0, reducer_sign=float(g["sign"]), teeth_output=g["e_zo"], teeth_pinion=g["e_zp"], module=g["e_m"],
                            wire_x=round(g["duct"][0], 3), wire_y=round(g["duct"][1], 3), wire_duct_d=2 * g["r_duct"]))
