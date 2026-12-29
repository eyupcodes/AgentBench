"""Compare a candidate benchmark report with a baseline report."""

import math

from pydantic import BaseModel

from agentbench.models.report import BenchmarkReport
from agentbench.models.result import RunStatus, TaskRunResult
from agentbench.reporting.formatter import _code_cell


class ReportComparison(BaseModel):
    """Differences between a baseline and a candidate report."""

    baseline_pass_rate: float
    candidate_pass_rate: float
    pass_rate_delta: float
    baseline_average_score: float
    candidate_average_score: float
    average_score_delta: float
    max_pass_rate_drop: float
    max_score_drop: float | None = None
    newly_failing: list[str]
    newly_passing: list[str]
    only_in_baseline: list[str]
    only_in_candidate: list[str]
    warnings: list[str]
    regressed: bool

    @property
    def passed(self) -> bool:
        return not self.regressed


def _passed(result: TaskRunResult) -> bool:
    return result.status == RunStatus.SUCCESS and result.passed


def _by_id(report: BenchmarkReport) -> dict[str, TaskRunResult]:
    return {r.task_id: r for r in report.results}


def compare_reports(
    baseline: BenchmarkReport,
    candidate: BenchmarkReport,
    *,
    max_pass_rate_drop: float = 0.0,
    max_score_drop: float | None = None,
    allow_missing_tasks: bool = False,
) -> ReportComparison:
    """Compare two reports; ``regressed`` is set when a gated metric dropped.

    The pass rate (in percent) may drop by at most ``max_pass_rate_drop`` points.
    The average score (0..1) is only gated when ``max_score_drop`` is given.
    A task that passed in the baseline and does not in the candidate is listed
    as newly failing even when other tasks improved and the totals did not move.
    A task that passed in the baseline and is absent from the candidate (a crashed
    or truncated run, a deleted task) counts as a regression unless
    ``allow_missing_tasks`` is true, because dropping tasks can hide failures.
    """
    if not (math.isfinite(max_pass_rate_drop) and max_pass_rate_drop >= 0):
        raise ValueError("max pass rate drop must be a finite number >= 0")
    if max_score_drop is not None and not (
        math.isfinite(max_score_drop) and max_score_drop >= 0
    ):
        raise ValueError("max score drop must be a finite number >= 0")

    base, cand = _by_id(baseline), _by_id(candidate)
    shared = [task_id for task_id in base if task_id in cand]
    newly_failing = [t for t in shared if _passed(base[t]) and not _passed(cand[t])]
    newly_passing = [t for t in shared if not _passed(base[t]) and _passed(cand[t])]

    warnings = []
    if baseline.suite_name != candidate.suite_name:
        warnings.append(
            f"suite names differ ({baseline.suite_name!r} vs {candidate.suite_name!r})"
        )
    elif baseline.suite_version != candidate.suite_version:
        warnings.append(
            "suite versions differ "
            f"({baseline.suite_version!r} vs {candidate.suite_version!r})"
        )

    missing_passing = [t for t in base if t not in cand and _passed(base[t])]
    if missing_passing:
        warnings.append(
            f"{len(missing_passing)} task(s) that passed in the baseline are "
            f"missing from the candidate: {', '.join(missing_passing)}"
        )

    base_rate, cand_rate = baseline.metrics.pass_rate, candidate.metrics.pass_rate
    base_score = baseline.metrics.average_score
    cand_score = candidate.metrics.average_score
    # Rounding keeps float noise (0.1 + 0.2) from tripping a limit of exactly that.
    rate_regressed = round(base_rate - cand_rate, 9) > max_pass_rate_drop
    score_regressed = max_score_drop is not None and (
        round(base_score - cand_score, 9) > max_score_drop
    )
    return ReportComparison(
        baseline_pass_rate=base_rate,
        candidate_pass_rate=cand_rate,
        pass_rate_delta=round(cand_rate - base_rate, 2),
        baseline_average_score=base_score,
        candidate_average_score=cand_score,
        average_score_delta=round(cand_score - base_score, 4),
        max_pass_rate_drop=max_pass_rate_drop,
        max_score_drop=max_score_drop,
        newly_failing=newly_failing,
        newly_passing=newly_passing,
        only_in_baseline=[t for t in base if t not in cand],
        only_in_candidate=[t for t in cand if t not in base],
        warnings=warnings,
        regressed=rate_regressed
        or score_regressed
        or (bool(missing_passing) and not allow_missing_tasks),
    )


def _groups(comparison: ReportComparison) -> list[tuple[str, list[str]]]:
    return [
        ("Newly failing", comparison.newly_failing),
        ("Newly passing", comparison.newly_passing),
        ("Only in baseline", comparison.only_in_baseline),
        ("Only in candidate", comparison.only_in_candidate),
    ]


def format_comparison(comparison: ReportComparison) -> str:
    """Plain-text summary for the terminal."""
    verdict = "FAIL: the candidate regressed" if comparison.regressed else "PASS"
    lines = [
        verdict,
        f"  pass rate: {comparison.baseline_pass_rate:g}% -> "
        f"{comparison.candidate_pass_rate:g}% ({comparison.pass_rate_delta:+g} points,"
        f" allowed drop {comparison.max_pass_rate_drop:g})",
        f"  average score: {comparison.baseline_average_score:.3f} -> "
        f"{comparison.candidate_average_score:.3f} "
        f"({comparison.average_score_delta:+.3f}"
        + (
            ""
            if comparison.max_score_drop is None
            else f", allowed drop {comparison.max_score_drop:g}"
        )
        + ")",
    ]
    for label, ids in _groups(comparison):
        if ids:
            lines.append(f"  {label} ({len(ids)}): {', '.join(ids)}")
    lines.extend(f"  warning: {w}" for w in comparison.warnings)
    return "\n".join(lines)


def generate_markdown_comparison(comparison: ReportComparison) -> str:
    """Markdown summary, short enough for a pull request comment."""
    verdict = (
        "❌ **Regression**: the candidate is worse than the baseline."
        if comparison.regressed
        else "✅ **No regression**."
    )
    lines = [
        "# Benchmark Comparison",
        "",
        verdict,
        "",
        "| Metric | Baseline | Candidate | Δ |",
        "|---|---:|---:|---:|",
        f"| Pass rate | {comparison.baseline_pass_rate:g}% "
        f"| {comparison.candidate_pass_rate:g}% | {comparison.pass_rate_delta:+g} |",
        f"| Average score | {comparison.baseline_average_score:.3f} "
        f"| {comparison.candidate_average_score:.3f} "
        f"| {comparison.average_score_delta:+.3f} |",
        "",
    ]
    lines += [f"> ⚠️ {w}" for w in comparison.warnings]
    if comparison.warnings:
        lines.append("")
    for label, ids in _groups(comparison):
        if ids:
            items = ", ".join(_code_cell(task_id) for task_id in ids)
            lines += [f"**{label}** ({len(ids)}): {items}", ""]
    while lines and lines[-1] == "":
        lines.pop()
    return "\n".join(lines) + "\n"
