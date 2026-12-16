from pathlib import Path

import pytest

from rinsekit import cli
from rinsekit.spray import station

EXAMPLES = Path(__file__).resolve().parent.parent / "examples" / "spray"


def _eval(name: str) -> station.StationResult:
    return station.evaluate(station.load(EXAMPLES / name))


def _base_cfg(**overrides) -> dict:
    cfg = {
        "part": {"coverage_m": 1.0, "conveyor_speed_m_min": 1.5},
        "manual_reference": {"pressure_bar": 130, "flow_lpm": 7.5, "seconds_per_part": 60, "area_m2": 1.2},
        "bars": [{"nozzle": "hp:40030", "distance_m": 0.2}],
        "pump": {"kind": "plunger", "flow_lpm": 20, "max_pressure_bar": 150},
    }
    cfg.update(overrides)
    return cfg


def test_manual_reference_by_hand():
    m = station.ManualReference(pressure_bar=100, flow_lpm=6, seconds_per_part=60, area_m2=1.0)
    assert m.dose_l_per_m2 == pytest.approx(6.0)
    # 1e7 Pa · 1e-4 m³/s · 60 s = 60 kJ over 1 m²
    assert m.energy_kj_per_m2 == pytest.approx(60.0)
    assert m.peak_impact_bar > 0


def test_many_fans_dilute_the_impact():
    fans = _eval("panel_rinse_plunger.toml")
    turbo = _eval("panel_rinse_plunger_turbo_oscillating.toml")
    # Same 40 L/min plunger pump: 26 fans drag the pressure down, 16 rotary keep it.
    assert fans.point.flow_lpm == pytest.approx(40) == turbo.point.flow_lpm
    assert fans.point.nozzle_pressure_bar < 0.5 * turbo.point.nozzle_pressure_bar
    fan_peak = max(b.peak_impact_bar for b in fans.bars)
    turbo_peak = max(b.peak_impact_bar for b in turbo.bars)
    assert turbo_peak > 100 * fan_peak


def test_few_rotary_nozzles_on_plunger_pump_match_the_lance():
    r = _eval("panel_rinse_plunger_turbo_oscillating.toml")
    manual_peak = r.station.manual.peak_impact_bar
    assert r.warnings == []
    assert all(c.coverage == 1.0 for c in r.cavity)
    bottom = next(c for c in r.cavity if c.surface == "bottom")
    assert bottom.peak_impact_bar >= 0.5 * manual_peak


def test_multistage_pump_runs_near_the_top_of_its_curve():
    r = _eval("panel_rinse_multistage_turbo.toml")
    assert 15 < r.point.nozzle_pressure_bar < 22
    assert all(c.coverage == 1.0 for c in r.cavity)


def test_close_rotary_jets_at_20_bar_beat_a_distant_110_bar_lance():
    r = _eval("panel_rinse_multistage_turbo.toml")
    manual = r.station.manual
    assert manual.distance_m == pytest.approx(2.0)
    bottom = next(c for c in r.cavity if c.surface == "bottom")
    assert bottom.peak_impact_bar > manual.peak_impact_bar
    assert not any("Grease films need jet pressure" in w for w in r.warnings)


def test_lance_distance_matters_more_than_its_pressure():
    near = station.ManualReference(110, 5.7, 60, 1.2, distance_m=0.15)
    far = station.ManualReference(110, 5.7, 60, 1.2, distance_m=0.60)
    from rinsekit.spray import impact

    with impact.attenuation(0):  # geometry alone: 4× the distance, 16× less
        assert near.peak_impact_bar / far.peak_impact_bar == pytest.approx(16, rel=1e-6)
    assert near.peak_impact_bar / far.peak_impact_bar > 16  # plus the loss in air


def test_dose_equals_flow_over_swept_area():
    r = _eval("panel_rinse_plunger.toml")
    st = r.station
    swept_m2_per_min = st.conveyor_speed_m_min * st.coverage_m
    assert r.faces[0].dose_l_per_m2 == pytest.approx(r.point.flow_lpm / swept_m2_per_min)


def test_too_many_nozzles_suggests_a_size():
    r = station.evaluate(station.from_dict(_base_cfg()))
    assert any("size ≈" in w for w in r.warnings)


def test_hot_water_on_a_plastic_part_is_flagged():
    cfg = _base_cfg(heating={"target_c": 55})
    cfg["part"]["max_temperature_c"] = 40
    r = station.evaluate(station.from_dict(cfg))
    assert any("may deform" in w for w in r.warnings)


def test_gaps_are_flagged_unless_the_bar_oscillates():
    bar = {"nozzle": "turbo:020:20", "distance_m": 0.15, "count": 3}
    fixed = station.evaluate(station.from_dict(_base_cfg(bars=[bar])))
    assert any("gaps" in w for w in fixed.warnings)
    moving = station.evaluate(station.from_dict(_base_cfg(bars=[{**bar, "oscillating": True}])))
    assert not any("gaps" in w for w in moving.warnings)


def test_missing_wall_suggests_tilts():
    cfg = _base_cfg(cavity={"width_m": 0.3, "depth_m": 0.25})
    r = station.evaluate(station.from_dict(cfg))
    assert any("Add bars tilted" in w for w in r.warnings)


def test_cli_commands_run(capsys):
    assert cli.main(["spray", "station", str(EXAMPLES / "panel_rinse_plunger_turbo_oscillating.toml")]) == 0
    out = capsys.readouterr().out
    assert "Operating point" in out and "Cavity" in out
    assert cli.main(["spray", "nozzle", "hp:25030", "--pressure", "100"]) == 0
    assert cli.main(["spray", "impact", "turbo:030:20", "--pressure", "15", "--distances", "10", "25"]) == 0
    files = sorted(str(p) for p in EXAMPLES.glob("*.toml"))
    assert cli.main(["spray", "compare", *files]) == 0
    out = capsys.readouterr().out
    assert out.count("\n| ") >= len(files)


def test_design_mode_returns_duty_point():
    from rinsekit.spray import station
    from rinsekit.hydraulics import pumps
    st = station.load("examples/spray/panel_rinse_design_pump.toml")
    assert isinstance(st.pump, pumps.DutyRequest)
    r = station.evaluate(st)
    q = sum(b.flow_lpm for b in r.bars)
    assert abs(r.point.flow_lpm - q) < 1e-6
    assert abs(r.point.nozzle_pressure_bar - 20.0) < 1e-9
    assert r.point.pump_pressure_bar > 20.0
    text = station.report(r)
    assert "## Pump to look for" in text
    assert "multistage centrifugal" in text


def test_suggest_pump_type():
    from rinsekit.hydraulics import pumps
    assert "plunger" in pumps.suggest_pump_type(100)
    assert "multistage" in pumps.suggest_pump_type(20)
    assert "centrifugal" in pumps.suggest_pump_type(4)
