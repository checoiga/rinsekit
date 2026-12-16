import math

import pytest

from rinsekit.spray import designer, optimize

EXAMPLE = "examples/rinse_design/tray_with_pocket.toml"


def test_evaluate_moves_the_pipes_and_keeps_the_pocket_depth():
    b = designer.load(EXAMPLE)
    t = optimize.evaluate(b, optimize.Point(0.15, 2, 4))
    assert t.ok and t.shaft_kw > 0
    assert t.design.brief.distance_min_m == pytest.approx(0.15)
    assert t.design.brief.distance_max_m == pytest.approx(0.15 + b.cavity.depth_m)
    assert t.option.passes
    expected = t.option.result.hydraulic_kw * (1 + b.margin) ** 2 / b.pump_efficiency
    assert t.shaft_kw == pytest.approx(expected)


def test_small_search_finds_a_passing_layout_no_worse_than_its_starts():
    b = designer.load(EXAMPLE)
    seen = []
    s = optimize.search(b, distance_range=(0.12, 0.20), zones=1, starts=2, steps=3, seed=3,
                        progress=lambda n, t: seen.append(t))
    assert s.best is not None and s.evaluations == len(seen) <= 5
    ok = [t.shaft_kw for t in seen if t.ok]
    assert s.best.shaft_kw == pytest.approx(min(ok))
    assert 0.12 <= s.best.point.distance_m <= 0.20
    assert s.best.point.bars <= b.max_bars
    text = optimize.render(s)
    assert "Smallest pump search" in text and "(best)" in text


def test_bad_range():
    with pytest.raises(ValueError):
        optimize.search(designer.load(EXAMPLE), distance_range=(0.5, 0.2))


def test_from_dict():
    kw = optimize.from_dict({"search": {"distance_from_m": 0.1, "distance_to_m": 0.6, "zones": 3, "seed": 7}})
    assert kw == {"distance_range": (0.1, 0.6), "zones": 3, "seed": 7}
    assert math.isinf(optimize.Trial(optimize.Point(0.1, 1, 2), math.inf, None, None).shaft_kw)


def test_optimizador_button_runs_the_search():
    import tomllib

    from rinsekit.gui import server
    cfg = tomllib.load(open(EXAMPLE, "rb"))
    cfg["search"] = {"distance_from_m": 0.14, "distance_to_m": 0.17, "zones": 1, "starts": 1, "steps": 2}
    assert "found" not in server.calc_rinse(cfg)  # settings alone do not search
    cfg["optimize"] = True  # the Optimizador button
    out = server.calc_rinse(cfg)
    assert out["summary"][0]["label"] == "Optimizador"
    assert "Smallest pump search" in out["report"] and out["diagram"].startswith("<svg")


def test_one_pump_per_pipe_splits_the_flow():
    import tomllib
    cfg = tomllib.load(open(EXAMPLE, "rb"))
    cfg["pump"]["pumps"] = "per_pipe"
    d = designer.design(designer.from_dict(cfg))
    n, q1, p1 = designer.pump_duty(d)
    pipes = designer.physical_pipes(d)
    assert n == len(pipes) >= 2
    total = d.best.result.point.flow_lpm * (1 + d.brief.margin)
    assert q1 * n == pytest.approx(total)
    assert f"{n} × " in designer.render(d)


def test_missing_distance_is_found_by_the_optimizer():
    import tomllib

    from rinsekit.gui import server
    cfg = tomllib.load(open(EXAMPLE, "rb"))
    del cfg["bars"]["distance_min_m"]
    cfg["search"] = {"distance_from_m": 0.14, "distance_to_m": 0.17, "zones": 1, "starts": 1, "steps": 2}
    b = designer.from_dict(cfg)
    assert b.distance_auto
    out = server.calc_rinse(cfg)
    assert 0.14 <= out["found"]["bars.distance_min_m"] <= 0.17
    assert out["summary"][0]["label"] == "Optimizador"
    d = designer.design(b)
    assert d.notes[0].startswith("Pipe distance chosen by rinsekit")
