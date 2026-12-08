"""Build, validate, render and locally log Heimdall verdicts.

Heimdall is alert-only and advisory: a verdict is information, never an
instruction to kill, block, or change a process or deployment.  Every
verdict is written to a local JSON Lines log before any delivery is
attempted.  Verdicts are always labelled ``experimental`` and ``advisory``.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path

from jsonschema import Draft7Validator, FormatChecker

SCHEMA_VERSION = "2.0"
SCHEMA_PATH = Path(__file__).with_name("schema") / "verdict.schema.json"
_VALIDATOR = Draft7Validator(
    json.loads(SCHEMA_PATH.read_text(encoding="utf-8")),
    format_checker=FormatChecker(),
)

VERDICTS = ("CLEAN", "INFECTED", "UNCERTAIN", "INSUFFICIENT_DATA")


class VerdictValidationError(ValueError):
    """Raised when a verdict does not match the schema."""


def utc_timestamp() -> str:
    """Return an ISO-8601 UTC timestamp, for example 2026-11-26T05:34:00Z."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def top_syscalls(counts: Mapping[str, int], limit: int = 5) -> list[dict[str, object]]:
    """Return the highest-count syscalls, with names breaking ties."""
    ordered = sorted(counts.items(), key=lambda item: (-int(item[1]), str(item[0])))
    return [{"name": name, "count": int(count)} for name, count in ordered[:limit]]


def build_verdict(
    *,
    command: Sequence[str],
    counts: Mapping[str, int],
    total_syscalls: int,
    verdict: str,
    infected_probability: float | None,
    threshold_used: float,
    threshold_rationale: str,
    model_version: str,
    uncertainty_checks_fired: Sequence[str] = (),
    uncertainty_checks_skipped: Sequence[str] = (),
    nearest_training_similarity: float | None = None,
    unknown_feature_share: float | None = None,
    timestamp: str | None = None,
) -> dict[str, object]:
    """Build one verdict object.  Callers must validate it before delivery."""
    if verdict not in VERDICTS:
        raise ValueError(f"Unknown verdict {verdict!r}; expected one of {VERDICTS}")
    return {
        "schema_version": SCHEMA_VERSION,
        "timestamp": timestamp or utc_timestamp(),
        "command": " ".join(str(part) for part in command),
        "verdict": verdict,
        "infected_probability": infected_probability,
        "threshold_used": float(threshold_used),
        "threshold_rationale": str(threshold_rationale),
        "top_syscalls": top_syscalls(counts),
        "total_syscalls": int(total_syscalls),
        "model_version": str(model_version),
        "experimental": True,
        "advisory": True,
        "uncertainty_checks_fired": list(uncertainty_checks_fired),
        "uncertainty_checks_skipped": list(uncertainty_checks_skipped),
        "nearest_training_similarity": (
            None if nearest_training_similarity is None else float(nearest_training_similarity)
        ),
        "unknown_feature_share": (
            None if unknown_feature_share is None else float(unknown_feature_share)
        ),
    }


def validate_verdict(verdict: Mapping[str, object]) -> None:
    """Raise :class:`VerdictValidationError` if the verdict is not valid."""
    errors = sorted(_VALIDATOR.iter_errors(verdict), key=lambda error: error.path)
    if errors:
        first = errors[0]
        location = "/".join(str(part) for part in first.path) or "root"
        raise VerdictValidationError(f"{location}: {first.message}")


def render_verdict(verdict: Mapping[str, object]) -> str:
    """Return the canonical JSON text sent to stdout and to webhooks."""
    return json.dumps(verdict, sort_keys=True, separators=(",", ":"))


def append_verdict_log(path: str | Path, verdict: Mapping[str, object]) -> None:
    """Append one validated verdict as a JSON Lines record."""
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("a", encoding="utf-8") as handle:
        handle.write(render_verdict(verdict) + "\n")
