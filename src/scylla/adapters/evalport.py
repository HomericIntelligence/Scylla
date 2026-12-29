"""Convert Scylla grading results to and from the EvalPort interchange format.

The adapter returns plain dictionaries and has no dependency on the EvalPort
SDK. A single result can be wrapped in a complete ResultSet with
:func:`to_resultset` and validated with an EvalPort SDK or JSON Schema validator.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from scylla.metrics.grading import GradingResult

EVALPORT_VERSION = "1.0.0"
COMPOSITE_GRADER_ID = "gr_composite"

__all__ = ["from_openeval", "to_openeval", "to_resultset"]


def to_openeval(
    test_case_id: str,
    run_id: str,
    result: GradingResult,
    *,
    tier: str | None = None,
) -> dict[str, Any]:
    """Convert one :class:`GradingResult` to an EvalPort result entry.

    ``run_id`` belongs to the enclosing ResultSet rather than an individual
    result entry. It remains in this signature so callers can use the same
    identifiers when exporting an entry and building its ResultSet.

    Scylla-specific metrics are namespaced under ``metadata.scylla``. ``tier``
    is included there when supplied because EvalPort has no tier concept.
    """
    del run_id  # Run identity is represented by the enclosing ResultSet.
    passed = result.pass_rate == 1.0
    scylla_metadata: dict[str, Any] = {
        "impl_rate": result.impl_rate,
        "cost_of_pass": result.cost_of_pass,
        "letter_grade": result.letter_grade,
    }
    if tier is not None:
        scylla_metadata["tier"] = tier

    return {
        "test_case_id": test_case_id,
        "passed": passed,
        "grader_results": [
            {
                "grader_id": COMPOSITE_GRADER_ID,
                "type": "custom",
                "score": result.composite_score,
                "passed": passed,
            }
        ],
        "metadata": {"scylla": scylla_metadata},
    }


def from_openeval(result: Mapping[str, Any]) -> GradingResult:
    """Convert an EvalPort result entry previously exported by Scylla.

    The composite grader and ``metadata.scylla`` fields are required because
    implementation rate, cost of pass, and letter grade cannot otherwise be
    reconstructed from the portable EvalPort fields.

    Raises:
        ValueError: If the ``passed`` flag is missing, the composite grader or
            its score is missing, or the ``metadata.scylla`` mapping is
            missing or omits a required scalar field.

    """
    try:
        passed = result["passed"]
    except (KeyError, TypeError) as exc:
        raise ValueError("EvalPort result must contain passed") from exc

    try:
        grader = next(
            grader
            for grader in result["grader_results"]
            if grader["grader_id"] == COMPOSITE_GRADER_ID
        )
        score = float(grader["score"])
    except (KeyError, StopIteration, TypeError, ValueError) as exc:
        raise ValueError(f"EvalPort result must contain {COMPOSITE_GRADER_ID}") from exc

    scylla_metadata = result.get("metadata", {}).get("scylla")
    if not isinstance(scylla_metadata, Mapping):
        raise ValueError("EvalPort result must contain metadata.scylla")

    try:
        impl_rate = float(scylla_metadata["impl_rate"])
        cost_of_pass = float(scylla_metadata["cost_of_pass"])
        letter_grade = str(scylla_metadata["letter_grade"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("EvalPort result must contain metadata.scylla fields") from exc

    return GradingResult(
        pass_rate=1.0 if passed else 0.0,
        impl_rate=impl_rate,
        cost_of_pass=cost_of_pass,
        composite_score=score,
        letter_grade=letter_grade,
    )


def to_resultset(
    suite_id: str,
    run_id: str,
    started_at: str,
    results: Iterable[Mapping[str, Any]],
    *,
    completed_at: str | None = None,
) -> dict[str, Any]:
    """Wrap exported result entries in an EvalPort ResultSet with a summary.

    ``started_at`` and ``completed_at`` must be ISO 8601 timestamps. The
    caller controls timestamp precision and timezone, so no clock is read and
    exports remain deterministic.
    """
    entries = [dict(result) for result in results]
    if not entries:
        raise ValueError("An EvalPort ResultSet requires at least one result")

    scores = [float(result["grader_results"][0]["score"]) for result in entries]
    passed = sum(bool(result["passed"]) for result in entries)
    total = len(entries)
    resultset: dict[str, Any] = {
        "version": EVALPORT_VERSION,
        "suite_id": suite_id,
        "run_id": run_id,
        "started_at": started_at,
        "results": entries,
        "summary": {
            "total": total,
            "passed": passed,
            "failed": total - passed,
            "pass_rate": passed / total,
            "avg_score": sum(scores) / total,
        },
    }
    if completed_at is not None:
        resultset["completed_at"] = completed_at
    return resultset
