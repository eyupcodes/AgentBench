"""Unit tests for reporting and serialization."""

import tempfile
from pathlib import Path

from agentbench.models.event import TokenUsage, ToolCallEvent
from agentbench.models.report import BenchmarkReport
from agentbench.models.result import RunStatus, TaskRunResult
from agentbench.reporting.formatter import generate_markdown_report
from agentbench.reporting.json_report import load_report_json, save_report_json


def test_json_report_serialization():
    r1 = TaskRunResult(
        task_id="t1",
        task_name="Task 1",
        agent_name="MockAgent",
        status=RunStatus.SUCCESS,
        passed=True,
        overall_score=1.0,
        output="42",
    )
    report = BenchmarkReport.from_results(
        suite_name="MathSuite",
        agent_name="MockAgent",
        results=[r1],
    )

    with tempfile.TemporaryDirectory() as tmpdir:
        json_file = Path(tmpdir) / "report.json"
        saved = save_report_json(report, json_file)
        assert saved.exists()

        loaded = load_report_json(json_file)
        assert loaded.suite_name == "MathSuite"
        assert loaded.metrics.passed_tasks == 1
        assert loaded.results[0].output == "42"


def test_markdown_report_generation():
    r1 = TaskRunResult(
        task_id="t1",
        task_name="Task 1",
        agent_name="MockAgent",
        status=RunStatus.SUCCESS,
        passed=True,
        overall_score=1.0,
    )
    report = BenchmarkReport.from_results("DemoSuite", "MockAgent", [r1])
    md = generate_markdown_report(report)

    assert "# Benchmark Report: DemoSuite" in md
    assert "**100.0%**" in md
    assert "| `t1` | Task 1 | ✅ PASS |" in md


def test_mixed_results_metrics_survive_json_round_trip(tmp_path):
    results = [
        TaskRunResult(
            task_id=f"t{index}",
            task_name=f"Task {index}",
            agent_name="TestAgent",
            status=status,
            passed=passed,
            overall_score=score,
            execution_time_seconds=index / 10,
            retry_count=index - 1,
            tool_calls=[ToolCallEvent(tool_name="search" if passed else "lookup")],
            token_usage=TokenUsage(
                prompt_tokens=index * 10,
                completion_tokens=index,
                total_tokens=index * 11,
                estimated_cost_usd=index * 0.001,
            ),
        )
        for index, (status, passed, score) in enumerate(
            [
                (RunStatus.SUCCESS, True, 1.0),
                (RunStatus.SUCCESS, False, 0.5),
                (RunStatus.FAILURE, False, 0.25),
                (RunStatus.TIMEOUT, False, 0.0),
                (RunStatus.ERROR, False, 0.0),
            ],
            start=1,
        )
    ]
    report = BenchmarkReport.from_results("MixedSuite", "TestAgent", results)

    metrics = report.metrics
    assert metrics.total_tasks == 5
    assert metrics.passed_tasks == 1
    assert metrics.failed_tasks == 2
    assert metrics.timeout_tasks == 1
    assert metrics.error_tasks == 1
    assert metrics.pass_rate == 20.0
    assert metrics.average_score == 0.35
    assert metrics.total_execution_time_seconds == 1.5
    assert metrics.average_execution_time_seconds == 0.3
    assert metrics.total_tool_calls == 5
    assert metrics.average_tool_calls_per_task == 1.0
    assert metrics.total_retries == 10
    assert metrics.token_usage == TokenUsage(
        prompt_tokens=150,
        completion_tokens=15,
        total_tokens=165,
        estimated_cost_usd=0.015,
    )
    assert metrics.tool_usage_breakdown == {"search": 1, "lookup": 4}

    path = tmp_path / "nested" / "report.json"
    assert save_report_json(report, path) == path
    assert load_report_json(path) == report


def test_load_report_json_accepts_utf8_bom(tmp_path):
    report = BenchmarkReport.from_results("S", "Agent", [])
    path = tmp_path / "report.json"
    path.write_bytes(b"\xef\xbb\xbf" + report.model_dump_json().encode("utf-8"))

    assert load_report_json(path) == report


def test_empty_report_json_round_trip(tmp_path):
    report = BenchmarkReport.from_results("EmptySuite", "TestAgent", [])
    metrics = report.metrics
    assert metrics.total_tasks == 0
    assert metrics.pass_rate == 0.0
    assert metrics.average_score == 0.0
    assert metrics.average_execution_time_seconds == 0.0
    assert metrics.average_tool_calls_per_task == 0.0
    assert metrics.token_usage == TokenUsage()
    assert metrics.tool_usage_breakdown == {}

    path = tmp_path / "empty.json"
    save_report_json(report, path)
    assert load_report_json(path) == report


def test_print_cli_report_renders_bracketed_error_text():
    from io import StringIO

    from rich.console import Console

    from agentbench.reporting.formatter import print_cli_report

    result = TaskRunResult(
        task_id="t[/x]",
        task_name="Name [bold]",
        agent_name="agent",
        status=RunStatus.ERROR,
        error="ValueError: bad [/oops] and [Errno 2]",
    )
    report = BenchmarkReport.from_results("suite", "agent", [result])
    buffer = StringIO()

    print_cli_report(report, console=Console(file=buffer, width=200))

    output = buffer.getvalue()
    assert "bad [/oops] and [Errno 2]" in output
    assert "t[/x]" in output


def test_json_report_keeps_values_pydantic_cannot_serialize(tmp_path):
    class Opaque:
        def __repr__(self) -> str:
            return "<Opaque>"

    r1 = TaskRunResult(
        task_id="t1",
        task_name="Task 1",
        agent_name="MockAgent",
        status=RunStatus.SUCCESS,
        passed=True,
        overall_score=1.0,
        output={"value": Opaque(), "n": 1},
    )
    report = BenchmarkReport.from_results(
        suite_name="S", agent_name="MockAgent", results=[r1]
    )

    path = save_report_json(report, tmp_path / "report.json")

    loaded = load_report_json(path)
    assert loaded.results[0].output == {"value": "<Opaque>", "n": 1}


def _row_cells(line: str) -> list[str]:
    """Split a Markdown table row on unescaped pipes, without the outer ones."""
    import re

    return re.split(r"(?<!\\)\|", line)[1:-1]


def test_markdown_cells_escape_pipes_and_line_breaks():
    result = TaskRunResult(
        task_id="t|1",
        task_name="A | B",
        agent_name="MockAgent",
        status=RunStatus.ERROR,
        passed=False,
        overall_score=0.0,
        error="boom\nline2 | more\r\nline3",
    )
    report = BenchmarkReport.from_results("Demo|Suite", "MockAgent", [result])

    lines = generate_markdown_report(report).splitlines()
    rows = [line for line in lines if line.startswith("| `t")]

    assert len(rows) == 1
    cells = _row_cells(rows[0])
    assert len(cells) == 8
    assert cells[0].strip() == "`t\\|1`"
    assert cells[1].strip() == "A \\| B"
    assert cells[7].strip() == "boom line2 \\| more line3"


def test_markdown_task_id_with_a_backtick_stays_one_code_span():
    result = TaskRunResult(
        task_id="a`b",
        task_name="Task",
        agent_name="MockAgent",
        status=RunStatus.SUCCESS,
        passed=True,
        overall_score=1.0,
    )
    report = BenchmarkReport.from_results("Demo", "MockAgent", [result])

    assert "| ``a`b`` | Task |" in generate_markdown_report(report)


def _id_cell(task_id: str) -> str:
    result = TaskRunResult(
        task_id=task_id,
        task_name="Task",
        agent_name="MockAgent",
        status=RunStatus.SUCCESS,
        passed=True,
        overall_score=1.0,
    )
    report = BenchmarkReport.from_results("Demo", "MockAgent", [result])
    row = next(
        line
        for line in generate_markdown_report(report).splitlines()
        if "| Task |" in line
    )
    return row.split(" | Task |")[0].removeprefix("| ")


def test_markdown_task_id_fence_is_longer_than_any_backtick_run():
    assert _id_cell("a``**b**") == "```a``**b**```"
    assert _id_cell("`edge`") == "`` `edge` ``"


def test_markdown_task_ids_differing_in_spacing_stay_distinct():
    assert _id_cell("a  b") == "`a  b`"
    assert _id_cell("a b") == "`a b`"


def _html_report() -> BenchmarkReport:
    from agentbench.models.event import AgentEvent, EventType
    from agentbench.models.result import EvaluationResult

    nasty = TaskRunResult(
        task_id="<b>t1</b>",
        task_name="A & B",
        agent_name="MockAgent",
        status=RunStatus.FAILURE,
        output="<script>alert(1)</script>",
        error="boom <i>",
        tool_calls=[
            ToolCallEvent(
                tool_name="search<x>",
                tool_input={"q": "<img src=x>"},
                tool_output=object(),
            )
        ],
        events=[AgentEvent(event_type=EventType.THOUGHT, message="thinking <hard>")],
        evaluations=[
            EvaluationResult(evaluator_type="contains", passed=False, reason="no <tag>")
        ],
    )
    ok = TaskRunResult(
        task_id="t2",
        task_name="Fine",
        agent_name="MockAgent",
        status=RunStatus.SUCCESS,
        passed=True,
        overall_score=1.0,
        output={"answer": 42},
    )
    return BenchmarkReport.from_results("Suite <1>", "MockAgent", [nasty, ok])


def test_html_report_escapes_every_user_supplied_value():
    from agentbench.reporting import generate_html_report

    page = generate_html_report(_html_report())
    assert page.startswith("<!DOCTYPE html>")
    assert "<script" not in page
    for raw in ("<b>t1", "<img", "<i>", "<hard>", "<tag>", "search<x>", "Suite <1>"):
        assert raw not in page
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page
    assert "A &amp; B" in page


def test_html_report_shows_status_and_traces():
    from agentbench.reporting import generate_html_report

    page = generate_html_report(_html_report())
    assert '<td class="fail">FAIL</td>' in page
    assert '<td class="pass">PASS</td>' in page
    assert "Tool calls (1)" in page and "Events (1)" in page
    assert "&quot;answer&quot;: 42" in page


def test_html_report_shortens_very_long_payloads_and_handles_no_tasks():
    from agentbench.reporting import generate_html_report

    long = TaskRunResult(
        task_id="t",
        task_name="n",
        agent_name="a",
        status=RunStatus.SUCCESS,
        passed=True,
        output="x" * 20000,
    )
    page = generate_html_report(BenchmarkReport.from_results("s", "a", [long]))
    assert "15000 more characters" in page
    assert len(page) < 12000
    assert "<tbody>\n\n</tbody>" in generate_html_report(
        BenchmarkReport.from_results("s", "a", [])
    )
