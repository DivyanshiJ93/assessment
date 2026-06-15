"""
Rule-based dynamic scoring utilities.

Parses free-text scheme remarks to extract temporal activity windows,
application deadlines, and selection-rate signals, then converts them
into normalised [0, 100] scores.  No LLM is involved — this is the
fast, deterministic path called for every scheme.
"""

import re
from typing import Optional

# ---------------------------------------------------------------------------
# Month name → number mapping (abbreviations + full names)
# ---------------------------------------------------------------------------

MONTH_MAP: dict[str, int] = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}

# ---------------------------------------------------------------------------
# Parsers
# ---------------------------------------------------------------------------

_ACTIVE_RANGE_RE = re.compile(
    r"active\s+([a-z]+)\s*(?:-|to)\s*([a-z]+)", re.IGNORECASE
)
_DEADLINE_RE = re.compile(
    r"(?:applications?\s+closes?\s+in\s+"
    r"|deadline\s+(?:in\s+|:\s*)"
    r"|last\s+date\s+(?:in\s+|:\s*))"
    r"([a-z]+)",
    re.IGNORECASE,
)
_HIGH_SELECTION_RE = re.compile(
    r"high\s+(?:selection|approval)\s+(?:rate|probability)"
    r"|high\s+approval\s+probability"
    r"|special\s+category\s+preference",
    re.IGNORECASE,
)
_LOW_SELECTION_RE = re.compile(
    r"low\s+(?:selection|approval)\s+(?:rate|probability)"
    r"|low\s+approval\s+probability",
    re.IGNORECASE,
)


def parse_active_months(remarks: str) -> list[int]:
    """
    Extract the list of active months from a remarks string.

    Handles:
    - "Active Jan-March"  → [1, 2, 3]
    - "Active January to March" → [1, 2, 3]
    - "Active Nov-Feb" (year wrap) → [11, 12, 1, 2]

    Returns an empty list when no range is detected.
    """
    if not remarks:
        return []

    match = _ACTIVE_RANGE_RE.search(remarks)
    if not match:
        return []

    start = MONTH_MAP.get(match.group(1).lower())
    end = MONTH_MAP.get(match.group(2).lower())
    if not start or not end:
        return []

    if start <= end:
        return list(range(start, end + 1))

    # Wrap around year end (e.g. Nov → Feb)
    return list(range(start, 13)) + list(range(1, end + 1))


def parse_deadline_month(remarks: str) -> Optional[int]:
    """
    Extract the application-deadline month from remarks.

    Examples:
    - "Applications close in July"  → 7
    - "Deadline in December"        → 12

    Returns None when no deadline is found.
    """
    if not remarks:
        return None

    match = _DEADLINE_RE.search(remarks)
    if match:
        return MONTH_MAP.get(match.group(1).lower())

    return None


def parse_selection_rate(remarks: str) -> Optional[str]:
    """
    Detect whether remarks mention a high or low selection rate.

    Returns "high", "low", or None.
    """
    if not remarks:
        return None
    if _HIGH_SELECTION_RE.search(remarks):
        return "high"
    if _LOW_SELECTION_RE.search(remarks):
        return "low"
    return None


# ---------------------------------------------------------------------------
# Temporal score
# ---------------------------------------------------------------------------

def compute_temporal_score(
    remarks: str,
    current_month: int,
    *,
    active_boost: float = 100.0,
    inactive_penalty: float = 20.0,
    deadline_passed_score: float = 0.0,
    neutral_score: float = 60.0,
) -> float:
    """
    Return a temporal relevance score in [0, 100].

    Priority order:
    1. Deadline found and already passed → deadline_passed_score (default 0)
    2. Deadline found and it is this month → 70 (closing soon — still apply)
    3. Deadline found but not yet passed → neutral_score
    4. Active-month range found and current month is inside → active_boost (default 100)
    5. Active-month range found but current month is outside → inactive_penalty (default 20)
    6. No temporal metadata → neutral_score (default 60)

    All defaults are overridable so callers can pass values from config.
    """
    deadline = parse_deadline_month(remarks)
    if deadline is not None:
        if current_month > deadline:
            return deadline_passed_score
        if current_month == deadline:
            return round(active_boost * 0.7, 1)
        return neutral_score

    active_months = parse_active_months(remarks)
    if active_months:
        return active_boost if current_month in active_months else inactive_penalty

    return neutral_score
