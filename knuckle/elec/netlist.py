"""Netlist and pin plan from the DesignPoint and the requirements.

The pin plan for the XIAO ESP32-S3 is the checked one in docs/research/checks.json (not the researcher's first draft):
PWM D8/D9/D10, EN D3, current sense CS1 D0 and CS2 D1 (CS3 is computed, left open), SSI CSN D2 CLK D6 DO D7, I2C D4/D5,
CAN TX/RX on the back pads MTDO/MTDI (GPIO40/41, never D6 which prints boot messages).
"""
from __future__ import annotations
import math
from dataclasses import dataclass, field

from .parts import part, library


class Unsupported(ValueError):
    pass


@dataclass
class ModSpec:
    key: str                  # short name used in pin strings: "driver"
    lib: str                  # library id or built-in
    side: str                 # "front" | "rear"
    title: str
    fixed: tuple | None = None   # (x, y, theta) when the position is dictated


@dataclass
class NetSpec:
    key: str                  # "VM"
    pins: list[str]           # ["xt30.P", ...]
    wire_mm: float
    kind: str                 # power | phase | signal | ground
    current_a: float
    title: str
    signal: str = ""          # firmware signal name when there is one


def operating_point(sizing: dict, req: dict, motor: dict) -> dict:
    """Electrical operating numbers used for wire sizing and the power budget (amplitude convention, as in the schema)."""
    V = req["bus_v"]; R = motor["R"]; Kt = motor["Kt"]
    ratio = sizing["ratio"]; ip = sizing["i_peak_a"]; ic = sizing["i_cont_a"]
    w_m = req["speed_min_rad_s"] * ratio                       # motor shaft speed while delivering continuous torque
    eta_drv = 0.95                                              # estimate: inverter conduction + switching efficiency
    p_cont = 1.5 * R * ic ** 2 + Kt * ic * w_m
    p_peak = 1.5 * R * ip ** 2 + Kt * ip * w_m
    return {
        "w_m": w_m, "eta_drv": eta_drv,
        "i_bus_cont": p_cont / (V * eta_drv), "i_bus_peak": p_peak / (V * eta_drv),
        "p_cont_w": p_cont, "p_peak_w": p_peak,
        "i_ph_cont_rms": ic / math.sqrt(2), "i_ph_peak_rms": ip / math.sqrt(2), "i_ph_peak_amp": ip,
        "V": V,
    }


def build(sizing: dict, req: dict, motor: dict, motor_pads_xy_theta=None) -> tuple[list[ModSpec], list[NetSpec], dict, dict]:
    """-> (modules, nets, pin_map, operating point)."""
    mcu, drv = sizing["mcu"], sizing["driver"]
    lib = library()
    if mcu not in lib or lib[mcu]["role"] != "mcu" or mcu != "xiao-esp32s3":
        raise Unsupported(f"the electronics stage only has a checked pin plan for the XIAO ESP32-S3, not '{mcu}'")
    if drv not in lib or drv != "simplefoc-mini-v23":
        raise Unsupported(f"the electronics stage only knows the SimpleFOC Mini v2.3 driver (v1.1 has a different second pin row), not '{drv}'")
    op = operating_point(sizing, req, motor)
    can = bool(req.get("can_bus", True)); oenc = bool(req.get("output_encoder", True))
    mods = [
        ModSpec("mcu", mcu, "rear", "Microcontroller board"),
        ModSpec("driver", drv, "rear", "Motor driver board"),
        ModSpec("enc", "mt6701-yyc", "front", "Motor angle sensor board", fixed=(0.0, 0.0, None)),
        ModSpec("buck", "d45v5f5", "rear", "5 V regulator"),
        ModSpec("cap", "cap-470u-50v", "rear", "Bulk capacitor"),
        ModSpec("tvs", "tvs-5kp26a-th", "rear", "Surge clamp diode"),
        ModSpec("d5v", "schottky-1n5819", "rear", "5 V isolation diode"),
        ModSpec("xt30", "xt30-m", "rear", "Power input plug"),
        ModSpec("motor", "motor-pads", "front", "Motor wire pads"),
    ]
    if can:
        mods += [ModSpec("can", "can-pal", "rear", "CAN transceiver board"),
                 ModSpec("canout", "jst-can", "rear", "CAN bus terminal")]
    if oenc:
        mods.append(ModSpec("oenc", "harness-i2c", "front", "Output encoder lead pads"))

    I = op["i_bus_peak"]; Iph = op["i_ph_peak_rms"]
    nets = [
        NetSpec("VM", ["xt30.P", "tvs.K", "cap.P", "driver.VM", "buck.VIN"], 0.8, "power", I, "24 V supply to the driver"),
        NetSpec("PGND", ["xt30.N", "tvs.A", "cap.N", "driver.PGND", "buck.GND"], 0.8, "ground", I, "Power ground (supply return)"),
        NetSpec("GND", ["driver.GND1", "driver.GND2", "mcu.GND", "enc.GND"] + (["can.GND", "can.SLNT"] if can else [])
                + (["oenc.GND"] if oenc else []), 0.5, "ground", 0.6, "Signal ground (joined to the power ground on the driver board)"),
        NetSpec("M1", ["driver.M1", "motor.U"], 0.8, "phase", Iph, "Motor phase U"),
        NetSpec("M2", ["driver.M2", "motor.V"], 0.8, "phase", Iph, "Motor phase V"),
        NetSpec("M3", ["driver.M3", "motor.W"], 0.8, "phase", Iph, "Motor phase W"),
        NetSpec("5V_REG", ["buck.VOUT", "d5v.A"], 0.5, "power", 0.5, "5 V from the regulator"),
        NetSpec("5V", ["d5v.K", "mcu.5V"], 0.5, "power", 0.5, "5 V into the microcontroller"),
        NetSpec("3V3", ["mcu.3V3", "enc.VCC"] + (["can.VCC"] if can else []) + (["oenc.3V3"] if oenc else []),
                0.5, "power", 0.15, "3.3 V for the sensors"),
        NetSpec("PWM_A", ["mcu.D8", "driver.IN1"], 0.5, "signal", 0.01, "Phase A PWM", "PWM_A"),
        NetSpec("PWM_B", ["mcu.D9", "driver.IN2"], 0.5, "signal", 0.01, "Phase B PWM", "PWM_B"),
        NetSpec("PWM_C", ["mcu.D10", "driver.IN3"], 0.5, "signal", 0.01, "Phase C PWM", "PWM_C"),
        NetSpec("EN", ["mcu.D3", "driver.EN"], 0.5, "signal", 0.01, "Driver enable (also clears a latched fault)", "EN"),
        NetSpec("CS_A", ["mcu.D0", "driver.CS1"], 0.5, "signal", 0.01, "Phase A current sense", "CS_A"),
        NetSpec("CS_B", ["mcu.D1", "driver.CS2"], 0.5, "signal", 0.01, "Phase B current sense", "CS_B"),
        NetSpec("SSI_CSN", ["mcu.D2", "enc.Z"], 0.5, "signal", 0.01, "Angle sensor chip select", "ENC_CSN"),
        NetSpec("SSI_CLK", ["mcu.D6", "enc.B"], 0.5, "signal", 0.01, "Angle sensor clock", "ENC_CLK"),
        NetSpec("SSI_DO", ["mcu.D7", "enc.A"], 0.5, "signal", 0.01, "Angle sensor data", "ENC_DO"),
    ]
    pin_map = {"PWM_A": "GPIO7", "PWM_B": "GPIO8", "PWM_C": "GPIO9", "EN": "GPIO4", "CS_A": "GPIO1", "CS_B": "GPIO2",
               "ENC_CSN": "GPIO3", "ENC_CLK": "GPIO43", "ENC_DO": "GPIO44"}
    if oenc:
        nets += [NetSpec("SDA", ["mcu.D4", "oenc.SDA"], 0.5, "signal", 0.01, "Output encoder data (I2C)", "I2C_SDA"),
                 NetSpec("SCL", ["mcu.D5", "oenc.SCL"], 0.5, "signal", 0.01, "Output encoder clock (I2C)", "I2C_SCL")]
        pin_map.update({"I2C_SDA": "GPIO5", "I2C_SCL": "GPIO6"})
    if can:
        nets += [NetSpec("CAN_TX", ["mcu.MTDO", "can.TX"], 0.5, "signal", 0.01, "CAN transmit (from the MCU)", "CAN_TX"),
                 NetSpec("CAN_RX", ["mcu.MTDI", "can.RX"], 0.5, "signal", 0.01, "CAN receive (to the MCU)", "CAN_RX"),
                 NetSpec("CANH", ["can.CANH", "canout.H"], 0.5, "signal", 0.05, "CAN bus high"),
                 NetSpec("CANL", ["can.CANL", "canout.L"], 0.5, "signal", 0.05, "CAN bus low")]
        pin_map.update({"CAN_TX": "GPIO40", "CAN_RX": "GPIO41"})
    # sanity: every pin named exists in the library part
    byk = {m.key: m for m in mods}
    for n in nets:
        for p in n.pins:
            mk, pk = p.split(".")
            if pk not in part(byk[mk].lib).pins:
                raise Unsupported(f"{p}: no such pin on {byk[mk].lib}")
    # the same pin must not be on two nets
    seen = {}
    for n in nets:
        for p in n.pins:
            if p in seen:
                raise Unsupported(f"{p} is on both {seen[p]} and {n.key}")
            seen[p] = n.key
    return mods, nets, pin_map, op
