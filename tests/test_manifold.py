import pytest

from rinsekit import cli
from rinsekit.spray import manifold, station

K = 10 / 2 ** 0.5  # nozzle passing 10 L/min at 2 bar


def test_flows_add_up_and_mean_is_the_design_flow():
    r = manifold.solve(K, 20, 0.1, 20.9, 10)
    assert r.inlet_flow_lpm == pytest.approx(sum(r.nozzle_flows_lpm))
    assert r.inlet_flow_lpm / 20 == pytest.approx(10, rel=1e-4)


def test_each_nozzle_obeys_its_own_pressure():
    r = manifold.solve(K, 12, 0.1, 15.8, 10)
    for q, p in zip(r.nozzle_flows_lpm, r.nozzle_pressures_bar):
        assert q == pytest.approx(K * p ** 0.5, rel=1e-9)


def test_wide_bar_is_uniform_narrow_bar_is_not():
    wide = manifold.solve(K, 20, 0.1, 77.9, 10)
    narrow = manifold.solve(K, 20, 0.1, 15.8, 10)
    assert wide.flow_variation < 0.01
    assert narrow.flow_variation > 0.10
    assert narrow.inlet_pressure_bar > wide.inlet_pressure_bar


def test_centre_feed_beats_end_feed():
    end = manifold.solve(K, 20, 0.1, 20.9, 10, feed="end")
    centre = manifold.solve(K, 20, 0.1, 20.9, 10, feed="center")
    assert centre.flow_variation < end.flow_variation
    assert len(centre.nozzle_flows_lpm) == 20


def test_odd_centre_feed_keeps_the_nozzle_count():
    r = manifold.solve(K, 7, 0.1, 20.9, 10, feed="center")
    assert len(r.nozzle_flows_lpm) == 7
    assert r.inlet_flow_lpm == pytest.approx(70, rel=1e-4)


def test_size_respects_limits_and_mechanical_minimum():
    r = manifold.size(K, 20, 0.1, 10)
    assert r.flow_variation <= 0.05 and r.inlet_velocity_m_s <= 5.0
    small = manifold.size(0.2, 4, 0.3, 2.0)
    assert small.nominal == '1/2"'
    assert manifold.size(0.2, 4, 0.3, 2.0, min_nominal='1/4"').nominal == '1/4"'


def test_single_nozzle_and_bad_inputs():
    r = manifold.solve(K, 1, 0.0, 15.8, 10)
    assert r.flow_variation == 0
    with pytest.raises(ValueError):
        manifold.solve(K, 5, 0.1, 15.8, 10, feed="side")
    with pytest.raises(ValueError):
        manifold.size(K, 5, 0.1, 10, schedule="160")


def test_station_reports_bar_pipe_and_length():
    cfg = {
        "part": {"coverage_m": 1.0, "conveyor_speed_m_min": 1.5},
        "bars": [{"nozzle": "hp:40010", "distance_m": 0.25}],
        "pump": {"kind": "plunger", "flow_lpm": 20, "max_pressure_bar": 150},
    }
    r = station.evaluate(station.from_dict(cfg))
    br = r.bars[0]
    assert br.pipe is not None and br.pipe.nominal
    expected = (br.layout.nozzle_count - 1) * br.layout.spacing_m + 2 * 0.05
    assert br.bar_length_m == pytest.approx(expected)
    assert "bar pipe" in station.report(r)


def test_station_checks_a_given_narrow_bar():
    cfg = {
        "part": {"coverage_m": 2.0, "conveyor_speed_m_min": 1.5},
        "bars": [{"nozzle": "iso:20:65", "distance_m": 0.2, "bar_diameter_mm": 9.2}],
        "pump": {"kind": "curve", "points_lpm_bar": [[0, 4.0], [400, 0.0]]},
    }
    r = station.evaluate(station.from_dict(cfg))
    assert r.bars[0].layout.nozzle_count >= 8
    assert any("difference between nozzles" in w for w in r.warnings)
    assert any("m/s at the bar inlet" in w for w in r.warnings)


def test_cli_manifold(capsys):
    assert cli.main(["spray", "manifold", "--nozzle", "iso:08", "--pressure", "3", "--count", "12",
                     "--spacing", "0.1"]) == 0
    out = capsys.readouterr().out
    assert "Bar pipe" in out
