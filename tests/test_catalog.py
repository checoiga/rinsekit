import pytest

from rinsekit.catalogs import altamira_tx as tx


def test_curves_pass_through_the_datasheet_points():
    for m in tx.models():
        assert m.head_m(0) == pytest.approx(m.head_shutoff_m)
        assert m.head_m(m.q_nominal_lpm) == pytest.approx(m.head_nominal_m)
        assert m.head_m(m.q_max_lpm) > 0


def test_every_series_is_loaded():
    assert {m.series for m in tx.models()} == set(tx.SERIES)
    assert len(tx.models()) == 167


def test_selection_meets_the_duty_and_prefers_small_motors():
    cands = tx.select(140, 16.8)
    assert cands
    for c in cands:
        assert c.head_at_duty_m >= c.duty_head_m
        assert c.model.q_min_lpm <= 140 <= c.model.q_max_lpm
    assert cands[0].model.hp == min(c.model.hp for c in cands)
    # with fixed nozzles the pump runs at or above the duty
    assert cands[0].run_flow_lpm >= 140 - 1e-6


def test_out_of_range_duty_has_no_candidate():
    assert tx.select(60, 110) == []  # pressure-washer duty: plunger pump
    assert "plunger pump" in "\n".join(tx.render_candidates(60, 110))
