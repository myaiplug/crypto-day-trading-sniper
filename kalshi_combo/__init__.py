"""Kalshi combo/RFQ research engine. Paper evaluation only; no order execution."""
from .probability import ComboDecision, combo_decision, simulate_joint_probability

__all__ = ["ComboDecision", "combo_decision", "simulate_joint_probability"]
