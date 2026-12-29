"""Tests for comparing a candidate benchmark report with a baseline."""

import pytest

from agentbench.models.report import BenchmarkReport
from agentbench.models.result import RunStatus, TaskRunResult
from agentbench.reporting import (
    compare_reports,
    format_comparison,
    generate_markdown_comparison,
)


def result(task_id: str, passed: bool, score: float | None = None) -> TaskRunResult:
    return TaskRunResult(
        task_id=task_id,
        task_name=f"Task {task_id}",
        agent_name="a",
        status=RunStatus.SUCCESS if passed else RunStatus.FAILURE,
        passed=passed,
        overall_score=(1.0 if passed else 0.0) if score is None else score,
    )


def report(
    outcomes: dict[str, bool], suite: str = "s", version: str = "1.0"
) -> BenchmarkReport:
    return BenchmarkReport.from_results(
        suite, "a", [result(t, ok) for t, ok in outcomes.items()], suite_version=version
    )


ALL_PASS = {"t1": True, "t2": True, "t3": True, "t4": True}


def test_identical_reports_do_not_regress() -> None:
    comparison = compare_reports(report(ALL_PASS), report(ALL_PASS))

    assert comparison.passed and not comparison.regressed
    assert comparison.pass_rate_delta == 0
    assert comparison.newly_failing == comparison.newly_passing == []
    assert format_comparison(comparison).startswith("PASS")


def test_a_lower_pass_rate_regresses_and_names_the_task() -> None:
    comparison = compare_reports(report(ALL_PASS), report({**ALL_PASS, "t2": False}))

    assert comparison.regressed
    assert comparison.newly_failing == ["t2"]
    assert comparison.pass_rate_delta == -25.0
    text = format_comparison(comparison)
    assert text.startswith("FAIL")
    assert "pass rate: 100% -> 75% (-25 points, allowed drop 0)" in text
    assert "Newly failing (1): t2" in text


def test_an_improvement_does_not_regress() -> None:
    base = report({**ALL_PASS, "t3": False})

    comparison = compare_reports(base, report(ALL_PASS))

    assert not comparison.regressed
    assert comparison.newly_passing == ["t3"]
    assert comparison.pass_rate_delta == 25.0


def test_max_pass_rate_drop_allows_a_small_drop() -> None:
    worse = report({**ALL_PASS, "t2": False})

    assert not compare_reports(report(ALL_PASS), worse, max_pass_rate_drop=25).regressed
    assert compare_reports(report(ALL_PASS), worse, max_pass_rate_drop=24.9).regressed


def test_a_broken_task_is_listed_even_when_the_totals_do_not_move() -> None:
    base = report({"t1": True, "t2": False})
    cand = report({"t1": False, "t2": True})

    comparison = compare_reports(base, cand)

    assert not comparison.regressed  # the pass rate is unchanged
    assert comparison.newly_failing == ["t1"]
    assert comparison.newly_passing == ["t2"]


def test_timeouts_and_errors_count_as_not_passed() -> None:
    cand = report(ALL_PASS)
    cand.results[0] = cand.results[0].model_copy(
        update={"status": RunStatus.TIMEOUT, "passed": False}
    )

    comparison = compare_reports(report(ALL_PASS), cand)

    assert comparison.newly_failing == ["t1"]


def test_average_score_is_only_gated_when_requested() -> None:
    base = BenchmarkReport.from_results("s", "a", [result("t1", True, 1.0)])
    cand = BenchmarkReport.from_results("s", "a", [result("t1", True, 0.8)])

    assert not compare_reports(base, cand).regressed
    gated = compare_reports(base, cand, max_score_drop=0.1)
    assert gated.regressed
    assert gated.average_score_delta == -0.2
    assert "allowed drop 0.1" in format_comparison(gated)
    assert not compare_reports(base, cand, max_score_drop=0.2).regressed


def test_tasks_present_in_only_one_report_are_listed_not_compared() -> None:
    base = report({"t1": True, "gone": True})
    cand = report({"t1": True, "new": False})

    comparison = compare_reports(base, cand)

    assert comparison.only_in_baseline == ["gone"]
    assert comparison.only_in_candidate == ["new"]
    assert comparison.newly_failing == []
    assert "Only in candidate (1): new" in format_comparison(comparison)


def test_different_suites_or_versions_warn() -> None:
    other_suite = compare_reports(report(ALL_PASS), report(ALL_PASS, suite="x"))
    other_version = compare_reports(report(ALL_PASS), report(ALL_PASS, version="2"))

    assert "suite names differ" in other_suite.warnings[0]
    assert "suite versions differ" in other_version.warnings[0]
    assert "warning: suite versions differ" in format_comparison(other_version)


@pytest.mark.parametrize("bad", [-1.0, float("nan"), float("inf")])
def test_invalid_thresholds_are_rejected(bad: float) -> None:
    with pytest.raises(ValueError, match="max pass rate drop"):
        compare_reports(report(ALL_PASS), report(ALL_PASS), max_pass_rate_drop=bad)
    with pytest.raises(ValueError, match="max score drop"):
        compare_reports(report(ALL_PASS), report(ALL_PASS), max_score_drop=bad)


def test_markdown_comparison_summarises_and_escapes_ids() -> None:
    base = report({"a|b": True, "t2": True})
    cand = report({"a|b": False, "t2": True})

    text = generate_markdown_comparison(compare_reports(base, cand))

    assert "❌ **Regression**" in text
    assert "| Pass rate | 100% | 50% | -50 |" in text
    assert "**Newly failing** (1): `a\\|b`" in text
    ok = generate_markdown_comparison(compare_reports(base, base))
    assert "✅ **No regression**" in ok
    assert "Newly failing" not in ok


def test_a_baseline_passing_task_missing_from_the_candidate_regresses() -> None:
    baseline = report({"t1": True, "t2": True, "t3": False, "t4": False})
    candidate = report({"t1": True})

    comparison = compare_reports(baseline, candidate)

    assert comparison.candidate_pass_rate > comparison.baseline_pass_rate
    assert comparison.regressed
    assert comparison.only_in_baseline == ["t2", "t3", "t4"]
    assert any("t2" in w and "missing" in w for w in comparison.warnings)
    assert format_comparison(comparison).startswith("FAIL")


def test_missing_tasks_are_allowed_on_request() -> None:
    baseline = report({"t1": True, "t2": True})
    candidate = report({"t1": True})

    comparison = compare_reports(baseline, candidate, allow_missing_tasks=True)

    assert not comparison.regressed
    assert any("t2" in w for w in comparison.warnings)


def test_a_missing_task_that_failed_in_the_baseline_does_not_regress() -> None:
    baseline = report({"t1": True, "t2": False})
    candidate = report({"t1": True})

    comparison = compare_reports(baseline, candidate)

    assert not comparison.regressed
    assert comparison.warnings == []
