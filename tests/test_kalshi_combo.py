import math

import numpy as np
import pytest

from kalshi_combo.probability import (
    combo_decision,
    estimate_fee_per_contract,
    simulate_joint_probability,
)
from kalshi_combo.store import ComboStore


def sample_legs():
    return [
        {"market_ticker": "BTC", "side": "yes", "spot": 100000, "strike": 99000,
         "sigma_ps": 0.00002, "secs_left": 900},
        {"market_ticker": "ETH", "side": "yes", "spot": 3500, "strike": 3400,
         "sigma_ps": 0.000025, "secs_left": 900},
    ]


def test_two_legs_are_simulated_jointly_and_reproducibly():
    legs = sample_legs()
    corr = [[1.0, 0.85], [0.85, 1.0]]
    a = simulate_joint_probability(legs, corr, simulations=20000, seed=42)
    b = simulate_joint_probability(legs, corr, simulations=20000, seed=42)
    assert a == b
    assert 0.0 <= a.probability <= 1.0
    independent = simulate_joint_probability(legs, np.eye(2), simulations=20000, seed=42)
    assert a.probability >= independent.probability


def test_combo_decision_uses_fee_and_conservative_probability():
    decision = combo_decision(
        sample_legs(), [[1.0, 0.7], [0.7, 1.0]], 0.50,
        simulations=20000, seed=3,
    )
    assert decision.estimated_cost == pytest.approx(0.50 + decision.fee_per_contract)
    assert decision.p_safe_lower <= decision.p_safe
    assert decision.edge == pytest.approx(decision.p_safe_lower - decision.estimated_cost)
    assert decision.action in {"PAPER_CANDIDATE", "PASS"}


def test_invalid_correlation_rejected():
    with pytest.raises(ValueError):
        simulate_joint_probability(sample_legs(), [[1, 1.2], [1.2, 1]], simulations=1000)


def test_three_legs_supported_four_rejected():
    legs = sample_legs() + [dict(sample_legs()[0], market_ticker="SOL")]
    assert simulate_joint_probability(legs, simulations=1000).simulations == 1000
    with pytest.raises(ValueError):
        simulate_joint_probability(legs + [dict(legs[0], market_ticker="X")], simulations=1000)


def test_fee_rounds_up_to_cent():
    assert estimate_fee_per_contract(0.5, 0.07) == 0.02


def test_sqlite_journal_records_evaluations_and_outcomes(tmp_path):
    store = ComboStore(tmp_path / "combo.sqlite3")
    store.record_evaluation(0.5, {"action": "PASS"}, sample_legs(), [[1, 0.5], [0.5, 1]])
    store.record_outcome("COMBO-1", "yes")
    assert store.counts()["evaluations"] == 1
    assert store.counts()["outcomes"] == 1
