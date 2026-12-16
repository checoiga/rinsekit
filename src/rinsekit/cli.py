"""rinsekit command line.

    rinsekit gui            # everything below in the browser
    rinsekit spray design examples/rinse_design/tray_with_pocket.toml
    rinsekit spray optimize examples/rinse_design/tray_with_pocket.toml
    rinsekit spray station examples/spray/panel_rinse_multistage_turbo.toml
    rinsekit spray compare examples/spray/*.toml
    rinsekit spray nozzle hp:25030 --pressure 100
    rinsekit spray impact turbo:030:20 --pressure 15 --distances 10 25 50
    rinsekit spray manifold --nozzle hp:40010 --pressure 100 --count 8 --spacing 0.12
    rinsekit pump npsh --altitude 1600 --static -3 --loss 0.8 --temp 25 --npshr 4
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

from rinsekit.hydraulics import pumps
from rinsekit.spray import designer, impact, manifold, nozzles, optimize, station


# ---- pumps ------------------------------------------------------------------


def _pump_npsh(args: argparse.Namespace) -> int:
    p_atm = pumps.atmospheric_pressure_bar(args.altitude)
    a = pumps.npsh_available_m(p_atm, args.static, args.loss, args.temp)
    print(f"Atmospheric pressure at {args.altitude:g} m: {p_atm:.3f} bar")
    print(f"NPSH available: {a:.2f} m")
    if args.npshr is not None:
        m = pumps.cavitation_margin_m(a, args.npshr)
        print(f"Margin over NPSHr + 0.5 m: {m:+.2f} m → {'OK' if m >= 0 else 'CAVITATION RISK'}")
        return 0 if m >= 0 else 1
    return 0


# ---- graphical interface -------------------------------------------------------


def _gui(args: argparse.Namespace) -> int:
    from rinsekit.gui import server

    server.run(port=args.port, open_browser=not args.no_browser)
    return 0


# ---- spray ------------------------------------------------------------------


def _spray_station(args: argparse.Namespace) -> int:
    result = station.evaluate(station.load(args.config))
    print(station.report(result))
    return 1 if args.strict and result.warnings else 0


def _spray_design(args: argparse.Namespace) -> int:
    d = designer.design(designer.load(args.config))
    print(designer.render(d))
    if args.station_out and d.best is not None:
        Path(args.station_out).write_text(designer.station_toml(d), encoding="utf-8")
    return 0 if d.best is not None else 1


def _spray_optimize(args: argparse.Namespace) -> int:
    import tomllib
    cfg = tomllib.loads(Path(args.config).read_text(encoding="utf-8"))
    kw = optimize.from_dict(cfg)
    if args.distance_from is not None and args.distance_to is not None:
        kw["distance_range"] = (args.distance_from, args.distance_to)
    for k in ("zones", "seed", "steps"):
        if getattr(args, k) is not None:
            kw[k] = getattr(args, k)
    s = optimize.search(designer.from_dict(cfg), **kw,
                        progress=lambda n, t: print(f"  {n}: {t.point.distance_m * 100:.0f} cm, "
                                                   f"{t.point.pipes} pipes, {t.point.bars} directions → "
                                                   + (f"{t.shaft_kw:.1f} kW" if t.ok else "fails"),
                                                   file=sys.stderr))
    print(optimize.render(s))
    return 0 if s.best is not None else 1


def _spray_compare(args: argparse.Namespace) -> int:
    print(station.comparison_table([station.evaluate(station.load(p)) for p in args.configs]))
    return 0


def _spray_impact(args: argparse.Namespace) -> int:
    n = nozzles.parse(args.spec)
    print(f"{n.name} at {args.pressure:g} bar")
    print("| distance cm | peak impact bar | mean impact bar |")
    print("|---|---|---|")
    for d, peak, mean in impact.impact_profile(n, args.pressure, [x / 100 for x in args.distances]):
        print(f"| {d * 100:.0f} | {peak:.3f} | {mean:.4f} |")
    return 0


def _spray_manifold(args: argparse.Namespace) -> int:
    n = nozzles.parse(args.nozzle)
    q = n.flow(args.pressure)
    r = manifold.size(n.k, args.count, args.spacing, q, args.feed, args.schedule, min_nominal=args.min_size)
    print(f"{args.count} × {n.name} at {args.pressure:g} bar ({q:.2f} L/min each), spaced {args.spacing * 100:g} cm")
    print(f"Bar pipe: {r.nominal} schedule {args.schedule} ({r.diameter_mm:g} mm), {args.feed}-fed")
    print(f"Inlet {r.inlet_flow_lpm:.1f} L/min at {r.inlet_velocity_m_s:.1f} m/s and {r.inlet_pressure_bar:.2f} bar; "
          f"{r.flow_variation:.1%} flow difference between nozzles")
    print(f"Bar length: {((args.count - 1) * args.spacing + 0.10) * 100:.0f} cm including 5 cm at each end")
    for w in r.warnings:
        print("Warning:", w)
    return 0


def _spray_nozzle(args: argparse.Namespace) -> int:
    n = nozzles.parse(args.spec)
    q = n.flow(args.pressure)
    print(f"{n.name}: K = {n.k:.3f} L/min/√bar")
    print(f"At {args.pressure:g} bar: {q:.2f} L/min, jet {nozzles.jet_velocity(args.pressure):.0f} m/s, "
          f"impact {nozzles.impact_force(q, args.pressure):.1f} N")
    if n.max_pressure_bar and args.pressure > n.max_pressure_bar:
        print(f"Warning: above the {n.max_pressure_bar:.0f} bar rating")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="rinsekit", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    top = parser.add_subparsers(dest="area", required=True)

    pump = top.add_parser("pump", help="pump checks").add_subparsers(dest="cmd", required=True)
    p = pump.add_parser("npsh", help="NPSH available and cavitation margin")
    p.add_argument("--altitude", type=float, default=0.0, help="m above sea level (open tank)")
    p.add_argument("--static", type=float, required=True, help="liquid level above pump inlet, m (negative = lift)")
    p.add_argument("--loss", type=float, default=0.0, help="suction line losses, m")
    p.add_argument("--temp", type=float, default=20.0, help="°C")
    p.add_argument("--npshr", type=float, help="NPSH required by the pump, m")
    p.set_defaults(func=_pump_npsh)

    p = top.add_parser("gui", help="open the rinse designer in the browser")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--no-browser", action="store_true", help="only start the server")
    p.set_defaults(func=_gui)

    spray = top.add_parser("spray", help="spray washing and rinsing").add_subparsers(dest="cmd", required=True)
    p = spray.add_parser("station", help="evaluate a wash/rinse station from a TOML file")
    p.add_argument("config")
    p.add_argument("--strict", action="store_true", help="exit with 1 if there are warnings")
    p.set_defaults(func=_spray_station)
    p = spray.add_parser("design", help="choose nozzles, bars, pipes and pump duty from a short brief")
    p.add_argument("config")
    p.add_argument("--station-out", help="also write the chosen layout as a station TOML file")
    p.set_defaults(func=_spray_design)
    p = spray.add_parser("optimize", help="search pipe distance and count for the smallest pump (multi-start)")
    p.add_argument("config")
    p.add_argument("--from", dest="distance_from", type=float, help="nearest pipe distance to try, m (default 0.08)")
    p.add_argument("--to", dest="distance_to", type=float, help="farthest pipe distance to try, m (default 0.35)")
    p.add_argument("--zones", type=int, help="distance zones, each with its own starts and descent (default 4)")
    p.add_argument("--steps", type=int, help="descent steps per zone (default 16)")
    p.add_argument("--seed", type=int, help="random seed; change it to check the result holds")
    p.set_defaults(func=_spray_optimize)
    p = spray.add_parser("compare", help="compare station designs side by side")
    p.add_argument("configs", nargs="+")
    p.set_defaults(func=_spray_compare)
    p = spray.add_parser("impact", help="impact pressure of one nozzle versus distance")
    p.add_argument("spec")
    p.add_argument("--pressure", type=float, required=True, help="bar")
    p.add_argument("--distances", type=float, nargs="+", default=[10, 15, 25, 40, 50], help="cm")
    p.set_defaults(func=_spray_impact)
    p = spray.add_parser("manifold", help="diameter and length of a spray bar")
    p.add_argument("--nozzle", required=True, help='e.g. "hp:40010", "turbo:025:20"')
    p.add_argument("--pressure", type=float, required=True, help="nozzle pressure, bar")
    p.add_argument("--count", type=int, required=True, help="nozzles on the bar")
    p.add_argument("--spacing", type=float, required=True, help="m between nozzles")
    p.add_argument("--feed", choices=["end", "center"], default="end")
    p.add_argument("--schedule", choices=["40", "80"], default="40")
    p.add_argument("--min-size", default='1/2"', help='smallest pipe accepted, e.g. 1/2"')
    p.set_defaults(func=_spray_manifold)

    p = spray.add_parser("nozzle", help="flow and impact of one nozzle")
    p.add_argument("spec", help='e.g. "hp:25030", "turbo:030:20", "iso:04"')
    p.add_argument("--pressure", type=float, required=True, help="bar")
    p.set_defaults(func=_spray_nozzle)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
