"""Self-contained HTML report with a collapsible trace for every task."""

import html
import json
from typing import Any

from agentbench.models.report import BenchmarkReport
from agentbench.models.result import RunStatus, TaskRunResult

_STYLE = """\
body{font:15px/1.5 system-ui,sans-serif;margin:2rem auto;max-width:70rem;padding:0 1rem;color:#1f2328}
table{border-collapse:collapse;width:100%;margin:1rem 0}
th,td{border-bottom:1px solid #d0d7de;padding:.35rem .6rem;text-align:left;vertical-align:top}
th{background:#f6f8fa}
.pass{color:#1a7f37;font-weight:600}
.fail{color:#cf222e;font-weight:600}
details{border:1px solid #d0d7de;border-radius:6px;margin:.5rem 0;padding:.3rem .8rem}
summary{cursor:pointer;font-weight:600}
pre{background:#f6f8fa;padding:.5rem;overflow-x:auto;white-space:pre-wrap;word-break:break-word}
"""

_MAX_CHARS = 5000


def _e(value: object) -> str:
    return html.escape(str(value))


def _pretty(value: Any) -> str:
    """Render any payload as escaped text, shortened when it is very long."""
    if isinstance(value, str):
        text = value
    else:
        try:
            text = json.dumps(value, indent=2, ensure_ascii=False, default=repr)
        except (TypeError, ValueError):
            text = repr(value)
    if len(text) > _MAX_CHARS:
        text = text[:_MAX_CHARS] + f"\n... ({len(text) - _MAX_CHARS} more characters)"
    return html.escape(text)


def _status(result: TaskRunResult) -> tuple[str, str]:
    if result.status == RunStatus.SUCCESS and result.passed:
        return "PASS", "pass"
    if result.status in (RunStatus.TIMEOUT, RunStatus.ERROR):
        return result.status.value.upper(), "fail"
    return "FAIL", "fail"


def _task_section(result: TaskRunResult) -> str:
    label, css = _status(result)
    parts = [
        f"<details><summary>{_e(result.task_id)} - {_e(result.task_name)} "
        f'<span class="{css}">{label}</span> {result.overall_score * 100:.0f}%</summary>'
    ]
    if result.error:
        parts.append(
            f"<p><strong>Error:</strong></p><pre>{_pretty(result.error)}</pre>"
        )
    parts.append(f"<p><strong>Output:</strong></p><pre>{_pretty(result.output)}</pre>")
    if result.evaluations:
        parts.append(
            "<h4>Evaluations</h4><table><tr><th>Evaluator</th><th>Result</th>"
            "<th>Score</th><th>Reason</th></tr>"
        )
        for ev in result.evaluations:
            verdict = (
                '<span class="pass">pass</span>'
                if ev.passed
                else '<span class="fail">fail</span>'
            )
            parts.append(
                f"<tr><td>{_e(ev.evaluator_type)}</td><td>{verdict}</td>"
                f"<td>{ev.score:.2f}</td><td>{_e(ev.reason or '')}</td></tr>"
            )
        parts.append("</table>")
    if result.tool_calls:
        parts.append(f"<h4>Tool calls ({len(result.tool_calls)})</h4>")
        for call in result.tool_calls:
            parts.append(
                f"<details><summary>{_e(call.tool_name)} ({_e(call.status)}, "
                f"{call.duration_ms:.0f} ms)</summary>"
                f"<p>Input</p><pre>{_pretty(call.tool_input)}</pre>"
                f"<p>Output</p><pre>{_pretty(call.tool_output)}</pre>"
                + (
                    f"<p>Error</p><pre>{_pretty(call.error)}</pre>"
                    if call.error
                    else ""
                )
                + "</details>"
            )
    if result.events:
        parts.append(f"<h4>Events ({len(result.events)})</h4><table>")
        for event in result.events:
            parts.append(
                f"<tr><td>{_e(event.timestamp.isoformat())}</td>"
                f"<td>{_e(event.event_type.value)}</td>"
                f"<td>{_e(event.message or '')}</td></tr>"
            )
        parts.append("</table>")
    parts.append("</details>")
    return "".join(parts)


def generate_html_report(report: BenchmarkReport) -> str:
    """Render ``report`` as one HTML page: inline CSS, no scripts, no network."""
    m = report.metrics
    rows = []
    for r in report.results:
        label, css = _status(r)
        rows.append(
            f"<tr><td>{_e(r.task_id)}</td><td>{_e(r.task_name)}</td>"
            f'<td class="{css}">{label}</td><td>{r.overall_score * 100:.0f}%</td>'
            f"<td>{r.execution_time_seconds:.2f}</td><td>{len(r.tool_calls)}</td>"
            f"<td>{r.retry_count}</td></tr>"
        )
    sections = "\n".join(_task_section(r) for r in report.results)
    title = f"Benchmark Report: {report.suite_name}"
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{_e(title)}</title>\n<style>\n{_STYLE}</style>\n</head>\n<body>\n"
        f"<h1>{_e(title)}</h1>\n"
        f"<p>Agent <code>{_e(report.agent_name)}</code>, suite version "
        f"<code>{_e(report.suite_version)}</code>, {_e(report.timestamp.isoformat())}</p>\n"
        f"<p>Pass rate <strong>{m.pass_rate}%</strong> ({m.passed_tasks}/{m.total_tasks}), "
        f"average score <strong>{m.average_score * 100:.1f}%</strong>, "
        f"{m.total_execution_time_seconds:.2f}s, {m.total_tool_calls} tool calls, "
        f"{m.total_retries} retries, {m.token_usage.total_tokens:,} tokens "
        f"(${m.token_usage.estimated_cost_usd:.4f})</p>\n"
        "<table><thead><tr><th>Task ID</th><th>Name</th><th>Status</th><th>Score</th>"
        "<th>Duration (s)</th><th>Tools</th><th>Retries</th></tr></thead>\n<tbody>\n"
        + "\n".join(rows)
        + "\n</tbody></table>\n<h2>Traces</h2>\n"
        + sections
        + "\n</body>\n</html>\n"
    )
