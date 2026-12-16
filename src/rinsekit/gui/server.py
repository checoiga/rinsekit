"""Local web interface for rinsekit.

    rinsekit gui            # opens http://localhost:8765 in the browser

Standard library only: an HTTP server on the local machine serves one page
(static/index.html) and a small JSON API. Nothing leaves the computer.

API
---
GET  /                          the page
GET  /api/examples              {module: [example names]}
GET  /api/example/<module>/<n>  the example's configuration as JSON
POST /api/<module>              configuration JSON → {summary, warnings, report}
                                or 400 {error}
"""

from __future__ import annotations

import json
from dataclasses import replace
import re
import threading
import tomllib
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path

from rinsekit import __version__
from rinsekit.catalogs import choose
from rinsekit.spray import designer, optimize, station

EXAMPLES_DIR = Path(__file__).resolve().parents[3] / "examples"
EXAMPLE_FOLDERS = {
    "spray": "spray",
    "rinse": "rinse_design",
}


# ---- calculations: configuration dict → result dict ------------------------------


def _card(label: str, value: str, status: str = "") -> dict:
    return {"label": label, "value": value, "status": status}


def _pump_choice_cards(flow_lpm: float, pressure_bar: float, pump_type: str, count: int = 1) -> list[dict]:
    c = choose.choose(flow_lpm, pressure_bar, pump_type)
    other = "piston" if c.pump_type == "multistage" else "multistage"
    names = {"multistage": "Multistage", "piston": "Piston / plunger"}
    each = f"{count} × " if count > 1 else ""
    return [_card(f"Pump to buy ({names[c.pump_type]}, {c.asked})", each + c.label(), "ok" if c.chosen else "warn"),
            _card("Why", c.reason),
            _card(f"Other option ({names[other]})", c.label(other))]


def calc_spray(cfg: dict) -> dict:
    r = station.evaluate(station.from_dict(cfg))
    bottom = next((c for c in r.cavity if c.surface == "bottom"), None)
    duty = getattr(r.station.pump, "margin", None)
    cards = []
    if duty is not None:
        cards.append(_card("Pump to look for",
                           f"{r.point.flow_lpm * (1 + duty):.0f} L/min @ {r.point.pump_pressure_bar * (1 + duty):.1f} bar", "ok"))
        cards += _pump_choice_cards(r.point.flow_lpm * (1 + duty), r.point.pump_pressure_bar * (1 + duty),
                                    str((cfg.get("pump") or {}).get("pump_type") or "auto"))
    cards += [
        _card("Nozzle pressure", f"{r.point.nozzle_pressure_bar:.0f} bar"),
        _card("Flow", f"{r.point.flow_lpm:.0f} L/min"),
        _card("Motor", f"≥ {r.motor_hp:g} HP"),
        _card("Peak impact on face", f"{max(b.peak_impact_bar for b in r.bars):.3f} bar"),
    ]
    if bottom:
        cards.append(_card("Peak at pocket bottom", f"{bottom.peak_impact_bar:.3f} bar"))
    pipes = [b for b in r.bars if b.pipe is not None]
    if pipes:
        widest = max(pipes, key=lambda b: b.pipe.diameter_mm)
        worst = max(b.pipe.flow_variation for b in pipes)
        cards.append(_card("Bar pipe", f"{widest.pipe.nominal or widest.pipe.diameter_mm} · {max(b.bar_length_m for b in pipes) * 100:.0f} cm",
                           "ok" if worst <= 0.05 else "warn"))
    if r.station.manual:
        cards.append(_card("Manual lance peak", f"{r.station.manual.peak_impact_bar:.4f} bar"))
    return {"summary": cards, "warnings": r.warnings, "report": station.report(r)}


def calc_rinse(cfg: dict) -> dict:
    search, found = None, None
    brief = designer.from_dict(cfg)
    if brief.distance_auto or cfg.get("optimize"):
        # the Optimizador button, or no pipe distance given: search it
        search = optimize.search(replace(brief, distance_auto=False), **optimize.from_dict(cfg))
        if search.best is not None:
            d = search.best.design
            t = search.best.point
            found = {"bars.distance_min_m": t.distance_m, "bars.pipes_per_side": t.pipes, "bars.max_bars": t.bars}
        else:
            d = designer.design(replace(brief, distance_auto=False))
    else:
        d = designer.design(brief)
    match = designer.match_to_pump(d) if d.best is not None and d.brief.match_pump else None
    if match is not None:
        d = match.design
    o = d.best
    if o is None:
        return {"summary": [_card("Result", "no layout meets the rules", "warn")],
                "warnings": d.notes, "report": designer.render(d)}
    r, m = o.result, d.brief.margin
    pipes = designer.physical_pipes(d)
    n_pumps, q1, p1 = designer.pump_duty(d)
    cards = [
        _card("Pump to look for", (f"{n_pumps} pumps, each " if n_pumps > 1 else "")
              + f"{q1:.0f} L/min @ {p1:.1f} bar", "ok"),
        _card("Conveyor speed" + (" (suggested)" if d.brief.conveyor_speed_auto else ""),
              f"{d.brief.conveyor_speed_m_min:g} m/min · {d.brief.line_rinse_time_s:.0f} s per part "
              f"(hand {d.brief.manual.seconds_per_part:g} s + {d.brief.rinse_time_margin_pct:g} %)",
              "ok" if d.brief.line_rinse_time_s >= d.brief.manual.seconds_per_part
              * (1 + d.brief.rinse_time_margin_pct / 100) * 0.999 else "warn"),
        _card("Nozzle", f"{o.full_name} · {o.nozzle_count} pieces, "
                        f"{r.bars[0].flow_per_nozzle_lpm:.1f} L/min each at {o.pressure_bar:g} bar"),
        _card("Pipes", f"{len(pipes)} {'oscillating' if o.oscillating else 'fixed'}, "
                       f"{max(len(p.nozzles) for p in pipes)} nozzles each"),
        _card("Pipe size", f"{pipes[0].pipe.nominal if pipes[0].pipe else '–'} · {max(p.length_m for p in pipes) * 100:.0f} cm"),
        _card("Supply pipe", designer._pipe_name(d.supply.diameter_mm, d.brief.schedule)),
        _card("Dose vs by hand", f"{o.dose:.1f} vs {d.brief.manual.dose_l_per_m2:.1f} L/m²"),
        _card("Jet force vs hand lance",
              f"{(o.impact_far_bar / d.brief.manual.peak_impact_bar - 1) * 100:+.0f} % "
              f"(min +{d.brief.impact_safety_pct:g} %"
              + (f", max +{d.brief.impact_max_pct:g} %)" if d.brief.impact_max_pct else ")")
              if d.brief.manual.peak_impact_bar > 0 else "–"),
    ]
    if o.cavity_tilt_deg is not None:
        cards.append(_card("Pocket bars tilt", f"{o.cavity_tilt_deg:g}°"))
    if match is not None:
        cards.append(_card("Pump to buy (matched to the nozzles)",
                           (f"{match.pumps} × " if match.pumps > 1 else "") + f"Altamira {match.model} · runs at "
                           f"{match.flow_each_lpm:.0f} L/min, {match.pump_bar:.1f} bar · nozzles {match.nozzle_bar:.1f} bar · "
                           f"force {match.force_pct:+.0f} % · {match.bep_ratio:.0%} of best-efficiency flow", "ok"))
    cards += _pump_choice_cards(q1, p1, d.brief.pump_type, n_pumps)
    rec = d.recommended
    if rec is not None and (rec.code, rec.oscillating) != (o.code, o.oscillating):
        cards.append(_card("rinsekit recommends",
                           f"{rec.full_name} × {rec.nozzle_count} · {rec.result.point.flow_lpm * (1 + m):.0f} L/min @ "
                           f"{rec.result.point.pump_pressure_bar * (1 + m):.1f} bar", "warn"))
    conv = designer.best_conventional(d)
    if not d.brief.restricted and conv is not None and conv is not o:
        cards.append(_card("With conventional tips",
                           f"{conv.full_name} × {conv.nozzle_count} · {conv.result.point.flow_lpm * (1 + m):.0f} L/min @ "
                           f"{conv.result.point.pump_pressure_bar * (1 + m):.1f} bar"))
    if search is not None and search.best is not None:
        t = search.best
        cards.insert(0, _card("Optimizador",
                              f"pipes {t.point.distance_m * 100:.0f} cm from the face · {t.point.pipes} pipe(s), "
                              f"{t.point.bars} jet directions · {t.shaft_kw:.1f} kW shaft ({search.evaluations} layouts tried)", "ok"))
    report = optimize.render(search) if search is not None else designer.render(d)
    out = {"summary": cards, "warnings": d.notes, "report": report, "diagram": designer.diagram_svg(d)}
    if found:
        out["found"] = found
    return out


CALCULATORS = {
    "rinse": calc_rinse,
    "spray": calc_spray,
}


def calculate(module: str, cfg: dict) -> tuple[int, dict]:
    """(HTTP status, body). Input mistakes come back as 400 with a readable message."""
    if module not in CALCULATORS:
        return HTTPStatus.NOT_FOUND, {"error": f"Unknown module {module!r}"}
    try:
        return HTTPStatus.OK, CALCULATORS[module](cfg)
    except KeyError as exc:
        return HTTPStatus.BAD_REQUEST, {"error": f"Missing value: {exc.args[0]}"}
    except TypeError as exc:
        missing = re.findall(r"'(\w+)'", str(exc)) if "missing" in str(exc) else []
        unexpected = re.search(r"unexpected keyword argument '(\w+)'", str(exc))
        if missing:
            return HTTPStatus.BAD_REQUEST, {"error": "Missing values: " + ", ".join(missing)}
        if unexpected:
            return HTTPStatus.BAD_REQUEST, {"error": f"Unknown input: {unexpected.group(1)}"}
        return HTTPStatus.BAD_REQUEST, {"error": str(exc)}
    except (ValueError, ZeroDivisionError) as exc:
        return HTTPStatus.BAD_REQUEST, {"error": str(exc) or exc.__class__.__name__}


def list_examples() -> dict[str, list[str]]:
    out = {}
    for module, folder in EXAMPLE_FOLDERS.items():
        d = EXAMPLES_DIR / folder
        out[module] = sorted(p.stem for p in d.glob("*.toml")) if d.is_dir() else []
    return out


def load_example(module: str, name: str) -> dict | None:
    folder = EXAMPLE_FOLDERS.get(module)
    if folder is None or not name.replace("_", "").isalnum():
        return None
    path = EXAMPLES_DIR / folder / f"{name}.toml"
    if not path.is_file():
        return None
    with open(path, "rb") as fh:
        return tomllib.load(fh)


# ---- HTTP ---------------------------------------------------------------------------


class Handler(BaseHTTPRequestHandler):
    server_version = "rinsekit"

    def log_message(self, fmt: str, *args) -> None:  # keep the terminal quiet
        pass

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, data: dict) -> None:
        self._send(status, json.dumps(data).encode("utf-8"), "application/json; charset=utf-8")

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            page = resources.files("rinsekit.gui").joinpath("static/index.html").read_bytes()
            page = page.replace(b"__VERSION__", __version__.encode())
            self._send(HTTPStatus.OK, page, "text/html; charset=utf-8")
        elif path == "/api/examples":
            self._json(HTTPStatus.OK, list_examples())
        elif path.startswith("/api/example/"):
            parts = path.split("/")
            cfg = load_example(parts[3], parts[4]) if len(parts) == 5 else None
            if cfg is None:
                self._json(HTTPStatus.NOT_FOUND, {"error": "No such example"})
            else:
                self._json(HTTPStatus.OK, cfg)
        else:
            self._json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?")[0]
        if not path.startswith("/api/"):
            self._json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
            return
        length = int(self.headers.get("Content-Length", "0"))
        if length > 1_000_000:
            self._json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "Input too large"})
            return
        try:
            cfg = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self._json(HTTPStatus.BAD_REQUEST, {"error": "Body is not valid JSON"})
            return
        status, body = calculate(path[len("/api/"):], cfg)
        self._json(status, body)


def make_server(port: int = 8765) -> ThreadingHTTPServer:
    # Bind to localhost only: the tool is for the person at this computer.
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def run(port: int = 8765, open_browser: bool = True) -> None:
    httpd = make_server(port)
    url = f"http://localhost:{httpd.server_address[1]}"
    print(f"rinsekit is running at {url}  (Ctrl+C to stop)")
    if open_browser:
        threading.Timer(0.5, webbrowser.open, args=(url,)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        httpd.server_close()
