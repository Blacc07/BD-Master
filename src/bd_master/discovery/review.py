"""Explicit human review states for discovery signals."""
from __future__ import annotations

from enum import StrEnum


class SignalReviewState(StrEnum):
    NEW = "NEW"
    IN_REVIEW = "IN_REVIEW"
    PROMOTED_TO_COMPANY = "PROMOTED_TO_COMPANY"
    DISMISSED = "DISMISSED"


ALLOWED_TRANSITIONS = {
    SignalReviewState.NEW: {SignalReviewState.IN_REVIEW, SignalReviewState.DISMISSED},
    SignalReviewState.IN_REVIEW: {
        SignalReviewState.NEW,
        SignalReviewState.PROMOTED_TO_COMPANY,
        SignalReviewState.DISMISSED,
    },
    SignalReviewState.PROMOTED_TO_COMPANY: set(),
    SignalReviewState.DISMISSED: {SignalReviewState.NEW},
}


def validate_transition(current: str, target: str) -> tuple[SignalReviewState, SignalReviewState]:
    current_state = SignalReviewState(current)
    target_state = SignalReviewState(target)
    if target_state not in ALLOWED_TRANSITIONS[current_state]:
        raise ValueError(f"Invalid signal review transition: {current_state.value} -> {target_state.value}")
    if target_state == SignalReviewState.PROMOTED_TO_COMPANY:
        raise ValueError("Use promote_signal() so promotion includes verified company and first-party evidence")
    return current_state, target_state
