"""Correlated terminal-price simulation for binary combo contracts.

sigma_ps is interpreted as log-return volatility per square-root second.
The model is deliberately separate from scoring.probability.calculate_score:
that module ranks technical setups and is not a calibrated settlement model.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from math import ceil, sqrt
from typing import Any, Mapping, Sequence

import numpy as np


@dataclass(frozen=True)
class Leg:
    market_ticker: str
    side: str
    spot: float
    strike: float
    sigma_ps: float
    secs_left: float

    @classmethod
    def from_mapping(cls, item: Mapping[str, Any]) -> "Leg":
        leg = cls(
            market_ticker=str(item.get("market_ticker", item.get("ticker", "unknown"))),
            side=str(item["side"]).lower(),
            spot=float(item["spot"]),
            strike=float(item["strike"]),
            sigma_ps=float(item["sigma_ps"]),
            secs_left=float(item["secs_left"]),
        )
        if leg.side not in {"yes", "no"}:
            raise ValueError("leg side must be 'yes' or 'no'")
        if leg.spot <= 0 or leg.strike <= 0:
            raise ValueError("spot and strike must be positive")
        if leg.sigma_ps < 0 or leg.secs_left < 0:
            raise ValueError("sigma_ps and secs_left cannot be negative")
        return leg


@dataclass(frozen=True)
class SimulationResult:
    probability: float
    wins: int
    simulations: int


@dataclass(frozen=True)
class ComboDecision:
    action: str
    p_joint: float
    p_stress: float
    p_safe: float
    p_safe_lower: float
    fee_per_contract: float
    estimated_cost: float
    edge: float
    simulations: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _correlation_matrix(correlation: Any, n: int) -> np.ndarray:
    if correlation is None:
        matrix = np.eye(n, dtype=float)
    else:
        matrix = np.asarray(correlation, dtype=float)
    if matrix.shape != (n, n):
        raise ValueError(f"correlation must have shape {(n, n)}")
    if not np.allclose(matrix, matrix.T, atol=1e-8):
        raise ValueError("correlation matrix must be symmetric")
    if not np.allclose(np.diag(matrix), 1.0, atol=1e-6):
        raise ValueError("correlation matrix diagonal must be 1")
    if np.any(np.abs(matrix) > 1.0 + 1e-8):
        raise ValueError("correlations must be between -1 and 1")
    eigenvalues = np.linalg.eigvalsh(matrix)
    if eigenvalues.min() < -1e-7:
        raise ValueError("correlation matrix must be positive semidefinite")
    return matrix


def _wilson_lower_bound(wins: int, total: int, z: float = 1.96) -> float:
    if total <= 0:
        raise ValueError("total simulations must be positive")
    p = wins / total
    denom = 1.0 + z * z / total
    center = p + z * z / (2.0 * total)
    margin = z * sqrt((p * (1.0 - p) + z * z / (4.0 * total)) / total)
    return max(0.0, (center - margin) / denom)


def _simulate(
    legs: Sequence[Leg],
    correlation: Any,
    simulations: int,
    seed: int | None,
    volatility_multiplier: float = 1.0,
    student_t_df: float | None = None,
) -> SimulationResult:
    if len(legs) < 2:
        raise ValueError("a combo requires at least two legs")
    if len(legs) > 3:
        raise ValueError("this engine intentionally limits combos to 2-3 legs")
    if simulations < 100:
        raise ValueError("simulations must be at least 100")
    corr = _correlation_matrix(correlation, len(legs))
    rng = np.random.default_rng(seed)
    normals = rng.multivariate_normal(np.zeros(len(legs)), corr, size=simulations)

    if student_t_df is not None:
        if student_t_df <= 2:
            raise ValueError("student_t_df must be greater than 2 for finite variance")
        # Shared chi-square scaling preserves cross-sectional dependence while
        # introducing fat-tailed common shocks. Normalize to unit variance.
        chi = rng.chisquare(student_t_df, size=(simulations, 1))
        normals = normals / np.sqrt(chi / student_t_df)
        normals *= sqrt((student_t_df - 2.0) / student_t_df)

    wins = np.ones(simulations, dtype=bool)
    for column, leg in enumerate(legs):
        horizon_vol = leg.sigma_ps * volatility_multiplier * sqrt(leg.secs_left)
        log_return = -0.5 * horizon_vol * horizon_vol + horizon_vol * normals[:, column]
        terminal = leg.spot * np.exp(log_return)
        leg_wins = terminal >= leg.strike if leg.side == "yes" else terminal <= leg.strike
        wins &= leg_wins

    count = int(wins.sum())
    return SimulationResult(count / simulations, count, simulations)


def simulate_joint_probability(
    legs: Sequence[Mapping[str, Any] | Leg],
    correlation: Any = None,
    simulations: int = 100_000,
    seed: int | None = 7,
    volatility_multiplier: float = 1.0,
    student_t_df: float | None = None,
) -> SimulationResult:
    parsed = [leg if isinstance(leg, Leg) else Leg.from_mapping(leg) for leg in legs]
    return _simulate(
        parsed, correlation, simulations, seed,
        volatility_multiplier=volatility_multiplier,
        student_t_df=student_t_df,
    )


def estimate_fee_per_contract(price: float, fee_rate: float = 0.07) -> float:
    """Conservative configurable fee estimate, rounded up to one cent.

    The 7% rate is a research default, not a claim that every Kalshi combo
    contract has this fee. Verify the market's current fee schedule before
    using this value for any real-money decision.
    """
    if not 0.0 < price < 1.0:
        raise ValueError("combo ask must be strictly between 0 and 1")
    if fee_rate < 0:
        raise ValueError("fee_rate cannot be negative")
    return ceil(fee_rate * price * (1.0 - price) * 100.0) / 100.0


def combo_decision(
    legs: Sequence[Mapping[str, Any] | Leg],
    correlation: Any,
    combo_ask: float,
    min_edge: float = 0.02,
    fee_rate: float = 0.07,
    simulations: int = 100_000,
    seed: int = 7,
    stress_volatility_multiplier: float = 1.30,
    stress_student_t_df: float = 3.0,
) -> ComboDecision:
    """Evaluate a YES-side combo quote. Never submits or accepts an RFQ."""
    if not 0.0 < combo_ask < 1.0:
        raise ValueError("combo_ask must be between 0 and 1, exclusive")
    if min_edge < 0:
        raise ValueError("min_edge cannot be negative")
    parsed = [leg if isinstance(leg, Leg) else Leg.from_mapping(leg) for leg in legs]
    base = _simulate(parsed, correlation, simulations, seed)
    stress = _simulate(
        parsed, correlation, simulations, seed + 1,
        volatility_multiplier=stress_volatility_multiplier,
        student_t_df=stress_student_t_df,
    )
    p_safe = min(base.probability, stress.probability)
    p_lower = min(
        _wilson_lower_bound(base.wins, base.simulations),
        _wilson_lower_bound(stress.wins, stress.simulations),
    )
    fee = estimate_fee_per_contract(combo_ask, fee_rate)
    estimated_cost = combo_ask + fee
    edge = p_lower - estimated_cost
    return ComboDecision(
        action="PAPER_CANDIDATE" if edge >= min_edge else "PASS",
        p_joint=base.probability,
        p_stress=stress.probability,
        p_safe=p_safe,
        p_safe_lower=p_lower,
        fee_per_contract=fee,
        estimated_cost=estimated_cost,
        edge=edge,
        simulations=simulations,
    )
