"""Research/validation/holdout split with structural single-use holdout access.

The locked holdout is the single most important defense against the failure
mode that destroys quant operations: the human tuning the system to the past.
Anything fittable (HAR-RV betas, Source-2 weights, slippage constants) is
frozen against the research split alone. Validation may be peeked at a small
number of times to sanity-check a fully-frozen design. The holdout is opened
exactly once, ever — its first read writes a receipt, and a second attempt
raises.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import json

RESEARCH_FRACTION = 0.60
VALIDATION_FRACTION = 0.20
HOLDOUT_UNLOCK_TOKEN = "I_AM_OPENING_THE_HOLDOUT_EXACTLY_ONCE_FOREVER"

V41_BETA_FIT_START = date(2021, 11, 1)
V41_BETA_FIT_END = date(2025, 3, 31)
V41_EXCLUDED_SANITY_START = date(2025, 3, 16)
V41_EXCLUDED_SANITY_END = date(2025, 3, 30)


@dataclass(frozen=True)
class SplitWindows:
    start: date
    research_end: date
    validation_end: date
    holdout_end: date

    def label(self, day: date) -> str:
        if day < self.start or day > self.holdout_end:
            raise ValueError(f"date {day} outside split range [{self.start}, {self.holdout_end}]")
        if day <= self.research_end:
            return "research"
        if day <= self.validation_end:
            return "validation"
        return "holdout"


V41_SPLIT = SplitWindows(
    start=date(2025, 4, 1),
    research_end=date(2025, 11, 30),
    validation_end=date(2026, 2, 21),
    holdout_end=date(2026, 5, 31),
)


def compute_split(start: date, end: date) -> SplitWindows:
    if end < start:
        raise ValueError("end must be >= start")
    total_days = (end - start).days + 1
    research_days = int(total_days * RESEARCH_FRACTION)
    validation_days = int(total_days * VALIDATION_FRACTION)
    if research_days < 1 or validation_days < 1 or research_days + validation_days >= total_days:
        raise ValueError(f"split is degenerate for {total_days} day(s)")
    research_end = start + timedelta(days=research_days - 1)
    validation_end = research_end + timedelta(days=validation_days)
    return SplitWindows(
        start=start,
        research_end=research_end,
        validation_end=validation_end,
        holdout_end=end,
    )


class HoldoutAlreadyOpenedError(RuntimeError):
    pass


class InvalidUnlockTokenError(ValueError):
    pass


def open_holdout_once(
    receipt_path: Path,
    unlock_token: str,
    *,
    operator: str,
    reason: str,
) -> dict:
    """First call writes a receipt and returns it. Every subsequent call raises.

    Deleting the receipt to re-open the lockbox is a destructive act that must
    be done deliberately at the filesystem level; the code path itself is
    single-use by design.
    """
    if unlock_token != HOLDOUT_UNLOCK_TOKEN:
        raise InvalidUnlockTokenError("incorrect unlock token")
    receipt = {
        "opened_at": datetime.now(timezone.utc).isoformat(),
        "operator": operator,
        "reason": reason,
    }
    receipt_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with receipt_path.open("x", encoding="utf-8") as handle:
            json.dump(receipt, handle, indent=2)
    except FileExistsError as exc:
        existing = json.loads(receipt_path.read_text(encoding="utf-8"))
        raise HoldoutAlreadyOpenedError(
            f"holdout already opened at {existing['opened_at']} by {existing['operator']}"
        ) from exc
    return receipt
