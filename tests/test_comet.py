import math

import pytest

from rinsekit.catalogs import comet


def test_catalog_size_and_sanity():
    ms = comet.models()
    assert len(ms) >= 170
    names = [m.model for m in ms]
    assert len(names) == len(set(names))
    for m in ms:
        assert m.flow_lpm > 0 and m.max_bar > 0 and m.kw > 0
        assert 0.3 < m.efficiency_at(m.max_bar) <= 0.95, m.model


def test_datasheet_values():
    by = {m.model: m for m in comet.models()}
    assert by["RWS 4030 E"].flow_lpm == 15.0 and by["RWS 4030 E"].max_bar == 207
    assert by["TWS 45100 S"].max_bar == 700
    assert by["IDS 2600"].flow_at(50) == 249
    assert by["APS 41"].kw_at(40) == pytest.approx(3.0)


def test_curve_scales_with_speed():
    m = {m.model: m for m in comet.models()}["APS 96"]
    assert m.flow_at(30, rpm=275) == pytest.approx(45)
    assert m.kw_at(30, rpm=275) == pytest.approx(2.75)
    assert m.flow_at(25) == pytest.approx(90.5)  # interpolated between 20 and 30 bar


def test_select_high_pressure_single_plunger():
    c = comet.select(14, 110)[0]
    assert c.count == 1 and c.model.kind == "plunger"
    assert c.flow_each_lpm == pytest.approx(14)
    assert c.rpm <= c.model.rpm


def test_select_big_flow_uses_membranes_in_parallel():
    c = comet.select(695, 13.4)[0]
    assert c.model.kind == "membrane"
    assert c.count * c.flow_each_lpm == pytest.approx(695)
    assert c.rpm >= c.model.rpm_min


def test_select_excludes_gas_engines_by_default():
    assert all(not c.model.gas_engine for c in comet.select(9.5, 150, count=20))
    assert any(c.model.gas_engine for c in comet.select(9.5, 150, count=50, include_gas=True))


def test_nothing_fits():
    assert comet.select(5000, 20) == []
    assert comet.select(10, 900) == []
    assert "No Comet" in "\n".join(comet.render_candidates(10, 900))


def test_choose_auto_and_by_hand():
    from rinsekit.catalogs import choose
    hi = choose.choose(14, 110)
    assert hi.pump_type == "piston" and hi.multistage is None
    lo = choose.choose(200, 8)
    assert lo.pump_type in ("multistage", "piston") and lo.chosen is not None
    forced = choose.choose(200, 8, "piston")
    assert forced.pump_type == "piston" and forced.piston is not None and forced.multistage is not None
    assert "by hand" in forced.reason
    assert choose.choose(200, 8, "multistage").pump_type == "multistage"
    with pytest.raises(ValueError):
        choose.choose(10, 10, "gear")
