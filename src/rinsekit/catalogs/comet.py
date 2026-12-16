"""Comet positive-displacement pumps: plunger (triplex), piston and membrane.

Values come from the public datasheets that Comet publishes on
cometdemexico.mx (fichas técnicas, 2026). Each pump is stored at its rated
speed. Plunger pumps give one rated point (flow, maximum pressure, power).
Membrane pumps and the YA piston pumps give a real curve: flow and absorbed
power at several pressures. Check the current datasheet before buying.
Prices are not stored.

How a positive-displacement pump works with fixed nozzles:

- Flow is set by the speed (rpm) and hardly changes with pressure.
- Pressure is set by the nozzles: P = P_design · (Q_pump / Q_design)².
- So you size the flow with the speed (pulleys or a variable-speed drive)
  and the nozzles do the rest. An unloader or relief valve is required.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

SOURCE = "Comet datasheets, cometdemexico.mx (2026)"
HP_TO_KW = 0.7457
PLUNGER_MIN_SPEED = 0.5   # belt-driven plunger pumps run down to about half speed
ASSUMED_EFFICIENCY = 0.85  # only used when a datasheet power figure is impossible

# (series, kind, drive, gas engine, rpm, min rpm or None,
#  [(model, L/min, max bar, HP or None, kW or None, note)])
_PLUNGER: list[tuple] = [
    ("AXD G", "plunger", "gasoline engine shaft", True, 3400, None, [
        ("AXD 2516 G", 9.0, 110, 2.9, None, ""), ("AXD 2518 G", 9.6, 114, 3.0, None, ""),
        ("AXD 2520 G", 9.6, 138, 3.8, None, ""), ("AXD 2527 G", 9.6, 186, 5.2, None, ""),
        ("AXD 3020 G", 10.2, 138, 4.1, None, ""), ("AXD 3025 G", 10.8, 172, 5.4, None, ""),
        ("AXD 3522 G", 12.7, 152, 5.6, None, ""), ("AXD 3525 G", 12.7, 172, 6.3, None, "")]),
    ("AXD E", "plunger", "electric motor flange, 2-pole", False, 3400, None, [
        ("AXD 2010 E", 7.2, 69, 1.4, None, ""), ("AXD 2020 E", 7.2, 138, 2.9, None, ""),
        ("AXD 2520 E", 9.6, 138, 3.8, None, ""), ("AXD 3020 E", 10.8, 138, 4.3, None, "")]),
    ("AXS Misting", "plunger", "electric motor flange, 4-pole 60 Hz", False, 1750, None, [
        ("AXS 0415", 1.7, 103, 0.5, None, ""), ("AXS 0615", 2.8, 103, 0.7, None, ""),
        ("AXS 0915", 3.8, 103, 1.0, None, ""), ("AXS 1010", 3.8, 69, 0.6, None, ""),
        ("AXS 1310", 5.0, 69, 1.0, None, ""), ("AXS 1315", 5.6, 103, 1.5, None, ""),
        ("AXS 2015", 7.5, 103, 2.0, None, "")]),
    ("BXD G", "plunger", "gasoline engine shaft", True, 3400, None, [
        ("BXD 2220 G", 8.4, 138, 3.4, None, ""), ("BXD 2525 G", 8.5, 165, 4.2, None, ""),
        ("BXD 2527 G", 9.0, 185, 4.8, None, ""), ("BXD 3020 G", 10.6, 138, 4.2, None, ""),
        ("BXD 3025 G", 11.1, 135, 5.1, None, "")]),
    ("FWS2", "plunger", "electric motor flange, 4-pole 60 Hz", False, 1750, None, [
        ("FWS2 3030", 10.9, 207, 5.8, None, ""), ("FWS2 3522", 13.6, 152, 5.2, None, ""),
        ("FWS2 3530", 13.7, 207, 7.0, None, ""), ("FWS2 4030", 15.7, 207, 7.5, None, ""),
        ("FWS2 4530", 17.5, 207, 10.0, None, ""), ("FWS2 5030", 18.8, 207, 10.0, None, ""),
        ("FWS2 5530", 21.0, 207, 10.5, None, "")]),
    ("FWD2", "plunger", "direct drive, 3400 rpm", False, 3400, None, [
        ("FWD2 4530", 16.5, 207, 9.5, None, ""), ("FWD2 4540", 16.5, 276, 12.6, None, ""),
        ("FWD2 5030", 19.2, 207, 11.0, None, ""), ("FWD2 5040", 19.2, 276, 14.7, None, "")]),
    ("LWD G", "plunger", "gasoline engine shaft", True, 3400, None, [
        ("LWD 2020 G", 8.2, 138, 3.0, None, ""), ("LWD 2520 G", 9.4, 138, 3.6, None, ""),
        ("LWD 2525 G", 9.4, 172, 4.5, None, ""), ("LWD 3020 G", 11.3, 138, 4.0, None, ""),
        ("LWD 3025 G", 11.3, 172, 5.0, None, ""), ("LWD 3515 G", 13.0, 103, 3.5, None, ""),
        ("LWD 3522 G", 13.0, 152, 5.0, None, "")]),
    ("LWS E", "plunger", "electric motor flange, 4-pole 60 Hz", False, 1750, None, [
        ("LWS 2015 E", 8.4, 103, 2.0, 1.5, ""), ("LWS 2020 E", 8.4, 138, 3.0, 2.2, ""),
        ("LWS 3010 E", 12.2, 69, 2.0, 1.5, ""), ("LWS 3020 E", 11.9, 138, 4.0, 3.0, ""),
        ("LWS 3520 E", 13.4, 138, 5.0, 3.7, "")]),
    ("LWD E", "plunger", "electric motor flange, 2-pole", False, 3400, None, [
        ("LWD 2015 E", 8.2, 103, 2.0, 1.5, ""), ("LWD 2020 E", 8.2, 138, 3.0, 2.2, ""),
        ("LWD 3020 E", 11.3, 138, 4.0, 3.0, ""), ("LWD 3522 E", 13.0, 152, 5.0, 3.7, "")]),
    ("LWD-K E", "plunger", "electric motor flange, 2-pole", False, 3400, None, [
        ("LWD-K 2020", 7.9, 138, 3.0, 2.2, ""), ("LWD-K 3020", 11.3, 138, 4.0, 3.0, "")]),
    ("LW Misting", "plunger", "electric motor flange, 4-pole 50 Hz", False, 1450, None, [
        ("LW 0509", 2.0, 60, 0.3, 0.2, ""), ("LW 0522", 2.0, 152, 1.0, 0.7, ""),
        ("LW 1009", 3.8, 60, 0.5, 0.4, ""), ("LW 1022", 3.8, 152, 1.5, 1.2, ""),
        ("LW 1509", 5.6, 60, 0.8, 0.6, ""), ("LW 1522", 5.6, 152, 2.0, 1.4, "")]),
    ("LWS Misting", "plunger", "electric motor flange, 4-pole 60 Hz", False, 1750, None, [
        ("LWS 0609", 3.0, 60, 0.5, 0.4, ""), ("LWS 1209", 4.5, 60, 0.7, 0.5, ""),
        ("LWS 1809", 7.3, 60, 1.1, 0.8, "")]),
    ("RWS E", "plunger", "electric motor flange, 4-pole 60 Hz", False, 1750, None, [
        ("RWS 3030 E", 11.3, 207, 6.0, 4.4, ""), ("RWS 3040 E", 11.3, 276, 7.9, 5.8, ""),
        ("RWS 3530 E", 13.6, 207, 7.2, 5.3, ""), ("RWS 4030 E", 15.0, 207, 8.1, 6.0, ""),
        ("RWS 4040 E", 15.1, 276, 10.5, 7.8, ""), ("RWS 4530 E", 16.7, 207, 8.8, 6.5, ""),
        ("RWS 5030 E", 18.6, 207, 9.8, 7.2, ""),
        ("RWS 5035 E", 18.6, 241, 6.0, 4.4, "datasheet power (6 HP) is below the hydraulic power; estimated instead"),
        ("RWS 5530 E", 21.4, 207, 11.2, 8.3, "")]),
    ("RWS S", "plunger", "solid shaft, belt or motor, 1750 rpm", False, 1750, None, [
        ("RWS 3540 S", 13.6, 276, 9.5, 7.0, ""), ("RWS 4022 S", 15.5, 152, 6.0, 4.4, ""),
        ("RWS 4030 S", 15.0, 207, 8.1, 6.0, ""), ("RWS 4040 S", 15.1, 276, 10.5, 7.8, ""),
        ("RWS 4045 S", 15.1, 310, 11.9, 8.8, ""), ("RWS 4540 S", 18.2, 276, 12.7, 9.4, ""),
        ("RWS 4545 S", 18.0, 310, 14.3, 10.7, ""), ("RWS 5030 S", 18.6, 207, 9.8, 7.2, ""),
        ("RWS 5040 S", 20.1, 276, 14.1, 10.3, ""), ("RWS 5045 S", 20.3, 310, 15.8, 11.8, ""),
        ("RWS 5530 S", 21.4, 207, 11.2, 8.3, ""), ("RWS 5535 S", 21.4, 241, 13.1, 9.6, ""),
        ("RWS 6040 S", 22.6, 276, 15.8, 11.6, ""), ("RWS 6045 S", 22.8, 310, 17.8, 13.3, ""),
        ("RWS 6520 S", 24.8, 138, 8.7, 6.4, ""), ("RWS 7020 S", 26.7, 138, 9.8, 7.2, ""),
        ("RWS 8022 S", 30.0, 152, 11.5, 8.6, ""), ("RWS 8522 S", 33.0, 152, 13.0, 9.7, ""),
        ("RWS 9518 S", 35.1, 152, 13.5, 10.1, ""), ("RWS 10018 S", 38.0, 124, 12.2, 9.1, "")]),
    ("TWN S", "plunger", "solid shaft, belt, 1000 rpm", False, 1000, None, [
        ("TWN 6036 S", 22.7, 248, 14.0, 10.3, ""), ("TWN 8025 S", 30.0, 172, 12.5, 9.3, "")]),
    ("TW S", "plunger", "solid shaft, belt or motor, 1450 rpm", False, 1450, None, [
        ("TW 4050 S", 14.8, 345, 12.8, 9.4, ""), ("TW 4550 S", 17.8, 345, 15.5, 11.5, ""),
        ("TW 5050 S", 20.0, 345, 17.5, 13.0, ""), ("TW 5550 S", 22.0, 345, 19.0, 14.2, ""),
        ("TW 7036 S", 26.6, 248, 16.5, 12.4, ""), ("TW 7050 S", 24.9, 345, 21.3, 15.9, "30 mm shaft"),
        ("TW 8030 S", 32.9, 207, 17.0, 12.7, ""), ("TW 8036 S", 32.6, 248, 20.5, 15.3, ""),
        ("TW 8040 S", 32.6, 276, 23.0, 16.9, "30 mm shaft"),
        ("TW 8044 S", 32.6, 303, 21.7, 16.2, "30 mm shaft"),
        ("TW 10025 S", 38.0, 172, 16.5, 12.5, ""), ("TW 11025 S", 42.5, 172, 18.5, 13.7, ""),
        ("TW 11030 S", 42.2, 207, 22.1, 16.5, "30 mm shaft"),
        ("TW 13022 S", 48.5, 152, 18.4, 13.5, ""), ("TW 14022 S", 53.5, 152, 20.3, 15.0, "24 or 30 mm shaft")]),
    ("TWS S", "plunger", "solid shaft, belt or motor, 1750 rpm", False, 1750, None, [
        ("TWS 5050 S", 20.0, 345, 17.5, 13.1, ""), ("TWS 5550 S", 21.2, 345, 19.0, 14.0, ""),
        ("TWS 7040 S", 26.3, 276, 18.5, 16.6, ""), ("TWS 8035 S", 31.5, 241, 19.5, 14.6, ""),
        ("TWS 9030 S", 35.0, 207, 19.0, 14.0, ""), ("TWS 10030 S", 40.5, 207, 20.0, 15.0, ""),
        ("TWS 13020 S", 50.5, 138, 12.2, 9.0, "")]),
    ("TW 500 S", "plunger", "solid shaft, belt or motor, 1450 rpm", False, 1450, None, [
        ("TW 3073 S", 10.5, 503, 13.3, 9.9, ""), ("TW 3573 S", 13.0, 503, 16.5, 12.1, ""),
        ("TW 4073 S", 14.8, 503, 18.8, 13.8, "24 mm shaft (30 mm: 15.2 L/min)"),
        ("TW 4573 S", 16.2, 503, 20.2, 14.9, ""), ("TW 5073 S", 19.9, 503, 25.2, 18.6, ""),
        ("TW 5573 S", 22.0, 503, 27.9, 20.5, "")]),
    ("TWS 500 S", "plunger", "solid shaft, belt or motor, 1750 rpm", False, 1750, None, [
        ("TWS 4073 S", 15.7, 503, 19.3, 14.6, ""), ("TWS 4573 S", 17.5, 503, 22.1, 16.3, ""),
        ("TWS 5073 S", 18.4, 503, 23.2, 17.1, ""), ("TWS 6073 S", 22.5, 503, 28.5, 21.0, ""),
        ("TWS 7073 S", 26.7, 503, 33.7, 24.7, "")]),
    ("TW 700 S", "plunger", "solid shaft, belt or motor", False, 1450, None, [
        ("TW 35100 S", 12.9, 700, 24.4, 17.9, ""), ("TW 40100 S", 14.2, 700, 26.9, 19.8, "")]),
    ("TWS 700 S", "plunger", "solid shaft, belt or motor", False, 1750, None, [
        ("TWS 40100 S", 15.5, 700, 29.4, 21.6, ""), ("TWS 45100 S", 17.1, 700, 32.5, 23.9, "")]),
    ("VRX V", "plunger", "vertical-shaft gasoline engine", True, 3200, None, [
        ("VRX 2017 V", 8.0, 110, 2.6, 1.9, ""), ("VRX 2022 V", 8.0, 152, 3.5, 2.6, ""),
        ("VRX 2522 V", 9.1, 152, 4.0, 2.9, "")]),
    ("ZWD G", "plunger", "gasoline engine shaft", True, 3400, None, [
        ("ZWD 3030 G", 11.0, 207, 6.0, 4.4, ""), ("ZWD 3035 G", 11.0, 240, 7.0, 5.1, ""),
        ("ZWD 3040 G", 11.0, 276, 7.9, 5.8,
         "datasheet prints 207 bar; the model name and its power mean 276 bar (4000 psi)"),
        ("ZWD 3530 G", 13.0, 207, 6.5, 4.8, ""), ("ZWD 3535 G", 13.0, 240, 7.6, 5.6, ""),
        ("ZWD 3540 G", 13.0, 276, 9.5, 7.0, ""), ("ZWD 4030 G", 15.0, 207, 7.5, 5.5, ""),
        ("ZWD 4035 G", 15.0, 240, 8.7, 6.4, ""), ("ZWD 4040 G", 15.0, 276, 11.0, 8.2, ""),
        ("ZWD 4530 G", 17.2, 207, 9.8, 7.2, ""), ("ZWD 5030 G", 19.2, 207, 10.8, 8.0, ""),
        ("ZWD 5530 G", 20.8, 207, 11.6, 8.7, "")]),
    ("MTP RW", "plunger", "motor pump with its own 3-phase motor (230/400 V, 50 Hz)", False, 1450, 1450, [
        ("MTP RW 15/170", 15.0, 170, 7.4, 5.5, ""), ("MTP RW 15/210", 15.0, 210, 9.3, 6.9, ""),
        ("MTP RW 15/230", 15.0, 230, 10.0, 7.5, ""), ("MTP RW 16/250", 16.0, 250, 11.4, 8.5, ""),
        ("MTP RW 21/160", 21.0, 160, 9.3, 6.9, ""), ("MTP RW 21/180", 21.0, 180, 10.0, 7.5, ""),
        ("MTP RW 21/200", 21.0, 200, 11.4, 8.5, "")]),
]

# Curves at the top rated speed: (model, kind, rpm, min rpm, max bar, [(bar, L/min, kW)])
_CURVES: list[tuple] = [
    ("YA 65", "piston", 650, 400, 50, [(0, 55, 0.6 * HP_TO_KW), (20, 55, 1.8 * HP_TO_KW),
                                      (30, 55, 3.4 * HP_TO_KW), (40, 55, 6.2 * HP_TO_KW),
                                      (50, 55, 7.7 * HP_TO_KW)]),
    ("YA 75", "piston", 650, 400, 60, [(0, 68, 0.7 * HP_TO_KW), (20, 68, 2.2 * HP_TO_KW),
                                      (30, 68, 4.1 * HP_TO_KW), (40, 68, 7.6 * HP_TO_KW),
                                      (50, 68, 9.5 * HP_TO_KW), (60, 68, 9.9 * HP_TO_KW)]),
    ("P 48", "membrane", 550, 400, 30, [(0, 64.2, 0.4), (10, 53.0, 1.3), (20, 52.3, 2.2), (30, 51.7, 3.0)]),
    ("BP 60 K", "membrane", 550, 400, 20, [(0, 65, 0.4), (5, 63, 0.8), (10, 62, 1.4), (15, 60, 1.9), (20, 58, 2.4)]),
    ("APS 31", "membrane", 550, 400, 40, [(0, 28, 0.3), (20, 27, 1.1), (30, 26, 1.5), (40, 25, 2.0)]),
    ("APS 41", "membrane", 550, 400, 40, [(0, 41, 0.3), (20, 40, 1.6), (30, 39, 2.3), (40, 38, 3.0)]),
    ("APS 51", "membrane", 550, 400, 40, [(0, 53.9, 0.4), (20, 52.4, 2.2), (30, 51.8, 3.1), (40, 50.7, 3.8)]),
    ("APS 61", "membrane", 550, 400, 40, [(0, 65.9, 0.5), (20, 64.2, 2.6), (30, 63.8, 3.8), (40, 62.3, 4.7)]),
    ("APS 71", "membrane", 550, 400, 50, [(0, 71.3, 0.7), (20, 69.6, 3.0), (30, 68.4, 4.2), (40, 67.8, 5.4),
                                         (50, 67.2, 6.7)]),
    ("APS 96", "membrane", 550, 400, 50, [(0, 94, 1.1), (20, 91, 3.9), (30, 90, 5.5), (40, 89, 7.0), (50, 88, 8.6)]),
    ("APS 101", "membrane", 550, 400, 50, [(0, 100, 0.8), (20, 97, 4.1), (30, 95, 5.8), (40, 94, 7.4), (50, 94, 9.1)]),
    ("APS 121", "membrane", 550, 400, 50, [(0, 120, 0.9), (20, 117, 4.9), (30, 116, 6.8), (40, 115, 8.8),
                                          (50, 115, 10.7)]),
    ("APS 141", "membrane", 550, 400, 50, [(0, 145, 1.1), (20, 142, 6.0), (30, 142, 8.4), (40, 141, 10.7),
                                          (50, 141, 13.1)]),
    ("APS 145", "membrane", 550, 400, 50, [(0, 149, 1.1), (20, 145, 6.0), (30, 144, 8.5), (40, 143, 10.8),
                                          (50, 142, 13.2)]),
    ("APS 166", "membrane", 550, 400, 50, [(0, 169, 1.3), (20, 166, 6.9), (30, 164, 9.6), (40, 163, 12.4),
                                          (50, 163, 15.1)]),
    ("IDS 1000", "membrane", 550, 400, 50, [(0, 101, 0.8), (20, 100, 4.2), (30, 99, 5.8), (40, 99, 7.5),
                                           (50, 99, 9.2)]),
    ("IDS 1201", "membrane", 550, 400, 50, [(0, 124, 1.9), (20, 122, 5.1), (30, 122, 7.3), (40, 121, 9.3),
                                           (50, 121, 11.4)]),
    ("IDS 1401", "membrane", 550, 400, 50, [(0, 137, 1.9), (20, 136, 5.3), (30, 135, 7.6), (40, 135, 9.9),
                                           (50, 135, 12.2)]),
    ("IDS 1400", "membrane", 550, 400, 50, [(0, 142, 1.1), (20, 138, 5.7), (30, 137, 8.1), (40, 136, 10.3),
                                           (50, 136, 12.5)]),
    ("IDS 1501", "membrane", 550, 400, 50, [(5, 149, 1.4), (20, 147, 5.7), (30, 147, 8.5), (40, 146, 11.2),
                                           (50, 144, 13.5)]),
    ("IDS 1701", "membrane", 550, 400, 50, [(5, 166, 2.2), (20, 165, 6.6), (30, 163, 9.2), (40, 162, 12.0),
                                           (50, 161, 14.6)]),
    ("IDS 2001", "membrane", 550, 400, 50, [(5, 185, 2.4), (20, 184, 7.3), (30, 183, 10.3), (40, 182, 13.5),
                                           (50, 182, 16.5)]),
    ("IDS 2200", "membrane", 550, 400, 50, [(0, 216, 1.6), (20, 210, 8.8), (30, 208, 12.3), (40, 208, 15.8),
                                           (50, 208, 19.3)]),
    ("IDS 2600", "membrane", 550, 400, 50, [(0, 259, 4.1), (20, 256, 10.4), (30, 254, 14.9), (40, 252, 19.3),
                                           (50, 249, 23.6)]),
]


def _interp(xs: list[float], ys: list[float], x: float) -> float:
    if x <= xs[0]:
        return ys[0]
    for i in range(1, len(xs)):
        if x <= xs[i]:
            t = (x - xs[i - 1]) / (xs[i] - xs[i - 1])
            return ys[i - 1] + t * (ys[i] - ys[i - 1])
    return ys[-1]


@dataclass
class Model:
    model: str
    series: str
    kind: str            # "plunger", "piston" or "membrane"
    drive: str
    gas_engine: bool
    rpm: float           # rated (top) speed
    rpm_min: float
    flow_lpm: float      # at rated speed and low pressure
    max_bar: float
    kw: float            # absorbed power at rated speed and max pressure
    curve: list[tuple[float, float, float]] = field(default_factory=list)  # (bar, L/min, kW)
    note: str = ""

    @property
    def hp(self) -> float:
        return self.kw / HP_TO_KW

    def flow_at(self, pressure_bar: float, rpm: float | None = None) -> float:
        """Delivered flow at a pressure and speed: proportional to speed."""
        n = (rpm or self.rpm) / self.rpm
        if self.curve:
            return n * _interp([c[0] for c in self.curve], [c[1] for c in self.curve], pressure_bar)
        return n * self.flow_lpm

    def kw_at(self, pressure_bar: float, rpm: float | None = None) -> float:
        """Absorbed power. Curves: read from the datasheet. Rated point only:
        about 10 % friction plus a part that grows with pressure."""
        n = (rpm or self.rpm) / self.rpm
        if self.curve:
            return n * _interp([c[0] for c in self.curve], [c[2] for c in self.curve], pressure_bar)
        return n * self.kw * (0.1 + 0.9 * pressure_bar / self.max_bar)

    def efficiency_at(self, pressure_bar: float) -> float:
        kw = self.kw_at(pressure_bar)
        return self.flow_at(pressure_bar) * pressure_bar / 600 / kw if kw > 0 else 0.0


def models() -> list[Model]:
    out = []
    for series, kind, drive, gas, rpm, rpm_min, items in _PLUNGER:
        lo = rpm_min if rpm_min is not None else rpm * PLUNGER_MIN_SPEED
        for name, q, p, hp, kw, note in items:
            kw = kw if kw is not None else hp * HP_TO_KW
            hyd = q * p / 600
            if kw < hyd / 0.95:  # impossible or over-rounded figure on the sheet
                kw = hyd / ASSUMED_EFFICIENCY
            out.append(Model(name, series, kind, drive, gas, rpm, lo, q, p, kw, note=note))
    for name, kind, rpm, rpm_min, pmax, pts in _CURVES:
        series = name.split()[0]
        drive = "belt, PTO or gearbox, 400–650 rpm" if kind == "piston" else "belt, PTO or gearbox, 400–550 rpm"
        out.append(Model(name, series, kind, drive, False, rpm, rpm_min, pts[0][1], pmax, pts[-1][2],
                         curve=list(pts)))
    return out


@dataclass
class Candidate:
    model: Model
    count: int             # pumps in parallel
    rpm: float             # speed each pump must turn
    flow_each_lpm: float
    kw_each: float
    pressure_bar: float

    @property
    def total_kw(self) -> float:
        return self.kw_each * self.count

    @property
    def speed_change(self) -> str:
        if abs(self.rpm - self.model.rpm) / self.model.rpm < 0.02:
            return "rated speed"
        if self.model.kind == "plunger" and "flange" in self.model.drive:
            return f"{self.rpm:.0f} rpm: variable-speed drive"
        if "motor pump" in self.model.drive or self.model.gas_engine:
            return f"{self.rpm:.0f} rpm: not adjustable, bypass the extra"
        return f"{self.rpm:.0f} rpm: pulleys or variable-speed drive"


def select(flow_lpm: float, pressure_bar: float, count: int = 3, max_parallel: int = 4,
           include_gas: bool = False, kinds: tuple[str, ...] = ("plunger", "piston", "membrane")
           ) -> list[Candidate]:
    """Pumps that deliver the flow at the pressure, alone or up to max_parallel
    in parallel, slowed down to match the flow when they are too big. Fewest
    pumps first, then the least power."""
    if flow_lpm <= 0 or pressure_bar <= 0:
        return []
    out = []
    for m in models():
        if m.kind not in kinds or (m.gas_engine and not include_gas) or m.max_bar < pressure_bar:
            continue
        q_top = m.flow_at(pressure_bar)
        n = max(1, math.ceil(flow_lpm / q_top - 1e-9))
        if n > max_parallel:
            continue
        rpm = m.rpm * flow_lpm / (n * q_top)
        if rpm < m.rpm_min * 0.999:
            if m.rpm_min >= m.rpm:   # fixed-speed motor pump: accept up to 15 % extra, bypassed
                if n * q_top > flow_lpm * 1.15:
                    continue
                rpm = m.rpm
            else:
                continue
        q_each = m.flow_at(pressure_bar, rpm)
        out.append(Candidate(m, n, rpm, q_each, m.kw_at(pressure_bar, rpm), pressure_bar))
    out.sort(key=lambda c: (c.count, round(c.total_kw, 1), c.model.max_bar))
    return out[:count]


def render_candidates(flow_lpm: float, pressure_bar: float) -> list[str]:
    cands = select(flow_lpm, pressure_bar)
    lines = ["## Catalog pumps that fit (Comet plunger, piston and membrane)"]
    if not cands:
        lines += [f"- No Comet electric model (up to 4 in parallel) gives {flow_lpm:.0f} L/min at "
                  f"{pressure_bar:.1f} bar.", ""]
        return lines
    lines += ["| Model | Type | Pumps | Speed | Flow each | Power each | Max pressure | Drive |",
              "|---|---|---|---|---|---|---|---|"]
    for c in cands:
        m = c.model
        lines.append(f"| {m.model} | {m.kind} | {c.count} | {c.speed_change} | {c.flow_each_lpm:.1f} L/min | "
                     f"{c.kw_each:.1f} kW ({c.kw_each / HP_TO_KW:.1f} HP) | {m.max_bar:g} bar | {m.drive} |")
    notes = [c.model.note for c in cands if c.model.note]
    lines += [""] + [f"- Note on {c.model.model}: {c.model.note}" for c in cands if c.model.note]
    lines += ([""] if notes else []) + [
        "Positive-displacement pumps: the speed sets the flow and the nozzles set the pressure. "
        "Fit an unloader or relief valve, and check the inlet (these pumps need a flooded suction). "
        f"Source: {SOURCE}.", ""]
    return lines
