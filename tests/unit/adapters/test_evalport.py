"""Tests for the dependency-free EvalPort grading-result adapter."""

import math

import pytest

from scylla.adapters.evalport import from_openeval, to_openeval, to_resultset
from scylla.metrics.grading import GradingResult, grade_run


@pytest.fixture
def passing_result() -> GradingResult:
    """Return a representative passing grading result."""
    return GradingResult(
        pass_rate=1.0,
        impl_rate=0.85,
        cost_of_pass=1.5,
        composite_score=0.925,
        letter_grade="A",
    )


def test_to_openeval_maps_grading_result(passing_result: GradingResult) -> None:
    """All Scylla metrics map to their documented EvalPort locations."""
    exported = to_openeval("test-001", "run-001", passing_result)

    assert exported == {
        "test_case_id": "test-001",
        "passed": True,
        "grader_results": [
            {
                "grader_id": "gr_composite",
                "type": "custom",
                "score": 0.925,
                "passed": True,
            }
        ],
        "metadata": {
            "scylla": {
                "impl_rate": 0.85,
                "cost_of_pass": 1.5,
                "letter_grade": "A",
            }
        },
    }


def test_openeval_round_trip_preserves_grading_result(
    passing_result: GradingResult,
) -> None:
    """Scylla-only fields survive a result-entry round trip."""
    exported = to_openeval("test-001", "run-001", passing_result, tier="T3")

    assert exported["metadata"]["scylla"]["tier"] == "T3"
    assert from_openeval(exported) == passing_result


def test_failed_run_round_trip_preserves_infinite_cost() -> None:
    """The existing failed-run cost-of-pass semantics are retained."""
    result = grade_run(passed=False, weighted_score=0.5, cost_usd=1.0)

    imported = from_openeval(to_openeval("test-001", "run-001", result))

    assert imported == result
    assert math.isinf(imported.cost_of_pass)


def test_to_resultset_builds_required_fields_and_summary(
    passing_result: GradingResult,
) -> None:
    """ResultSet rollups include both passing and failing entries."""
    failing_result = grade_run(passed=False, weighted_score=0.5, cost_usd=1.0)
    results = [
        to_openeval("test-001", "run-001", passing_result),
        to_openeval("test-002", "run-001", failing_result),
    ]

    resultset = to_resultset(
        "scylla-suite",
        "run-001",
        "2026-12-28T00:00:00Z",
        results,
        completed_at="2026-12-28T00:01:00Z",
    )

    assert resultset["version"] == "1.0.0"
    assert resultset["suite_id"] == "scylla-suite"
    assert resultset["run_id"] == "run-001"
    assert resultset["results"] == results
    assert resultset["summary"] == {
        "total": 2,
        "passed": 1,
        "failed": 1,
        "pass_rate": 0.5,
        "avg_score": pytest.approx((0.925 + 0.25) / 2),
    }


def test_to_resultset_rejects_empty_results() -> None:
    """Empty ResultSets violate EvalPort's minimum result count."""
    with pytest.raises(ValueError, match="at least one result"):
        to_resultset("suite", "run", "2026-12-28T00:00:00Z", [])


def test_from_openeval_requires_scylla_metadata() -> None:
    """Generic results cannot invent metrics absent from EvalPort."""
    with pytest.raises(ValueError, match=r"metadata\.scylla"):
        from_openeval(
            {
                "test_case_id": "test-001",
                "passed": True,
                "grader_results": [
                    {
                        "grader_id": "gr_composite",
                        "type": "custom",
                        "score": 1.0,
                        "passed": True,
                    }
                ],
            }
        )


def test_from_openeval_requires_composite_grader() -> None:
    """Results without the composite grader cannot be imported."""
    with pytest.raises(ValueError, match="gr_composite"):
        from_openeval(
            {
                "test_case_id": "test-001",
                "passed": True,
                "grader_results": [],
                "metadata": {
                    "scylla": {
                        "impl_rate": 0.5,
                        "cost_of_pass": 1.0,
                        "letter_grade": "B",
                    }
                },
            }
        )


def test_from_openeval_requires_passed_flag() -> None:
    """Results without the passed flag cannot be imported."""
    with pytest.raises(ValueError, match="passed"):
        from_openeval(
            {
                "grader_results": [
                    {
                        "grader_id": "gr_composite",
                        "type": "custom",
                        "score": 0.5,
                    }
                ],
                "metadata": {
                    "scylla": {
                        "impl_rate": 0.5,
                        "cost_of_pass": 1.0,
                        "letter_grade": "B",
                    }
                },
            }
        )


def test_from_openeval_requires_scylla_metric_fields() -> None:
    """Partial Scylla metadata cannot be imported with fabricated metrics."""
    with pytest.raises(ValueError, match=r"metadata\.scylla"):
        from_openeval(
            {
                "test_case_id": "test-001",
                "passed": True,
                "grader_results": [
                    {
                        "grader_id": "gr_composite",
                        "type": "custom",
                        "score": 0.5,
                    }
                ],
                "metadata": {"scylla": {"impl_rate": 0.5}},
            }
        )
