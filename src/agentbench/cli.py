"""Typer CLI interface for AgentBench."""

import asyncio
import os
import re
from pathlib import Path
from typing import NoReturn

import typer
from pydantic import ValidationError
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from agentbench import __version__
from agentbench.adapters.registry import get_adapter, list_adapters
from agentbench.evaluators.registry import build_evaluators_for_task, list_evaluators
from agentbench.loader import describe_validation_error, load_suite, save_suite
from agentbench.models.event import AgentEvent
from agentbench.models.task import (
    EvaluatorConfig,
    Task,
    TaskSuite,
    ToolDefinition,
    ToolParameter,
)
from agentbench.reporting.compare import (
    compare_reports,
    format_comparison,
    generate_markdown_comparison,
)
from agentbench.reporting.formatter import generate_markdown_report, print_cli_report
from agentbench.reporting.html_report import generate_html_report
from agentbench.reporting.json_report import load_report_json, save_report_json
from agentbench.runner.context import RunnerOptions
from agentbench.runner.runner import BenchmarkRunner

app = typer.Typer(
    name="agentbench",
    help="AgentBench: Clean, deterministic benchmarking & evaluation harness for AI agents and tool workflows.",
    add_completion=False,
)
console = Console()


def _version_callback(value: bool) -> None:
    if value:
        console.print(f"AgentBench version: [bold green]{__version__}[/]")
        raise typer.Exit()


@app.callback()
def main(
    version: bool = typer.Option(
        False,
        "--version",
        callback=_version_callback,
        is_eager=True,
        help="Show the AgentBench version and exit.",
    ),
) -> None:
    """AgentBench: Clean, deterministic benchmarking & evaluation harness for AI agents and tool workflows."""


def _positive_timeout(value: float | None) -> float | None:
    if value is not None and value <= 0:
        raise typer.BadParameter("must be greater than 0")
    return value


def _check_output_path(path: Path | None) -> None:
    """Exit before any task runs if ``path`` cannot be written.

    Nothing is created: the nearest existing ancestor must be a writable
    directory, because the report writers create missing parent directories.
    """
    if path is None:
        return
    problem = None
    if path.is_dir():
        problem = "is a directory"
    else:
        parent = path.absolute().parent
        while not parent.exists() and parent != parent.parent:
            parent = parent.parent
        if not parent.is_dir():
            problem = f"not a directory: {parent}"
        elif not os.access(parent, os.W_OK | os.X_OK):
            problem = f"directory is not writable: {parent}"
    if problem:
        console.print(
            f"[bold red]Failed to write report:[/] {escape(str(path))}: "
            f"{escape(problem)}"
        )
        raise typer.Exit(code=1)


def _same_file(first: Path, second: Path) -> bool:
    if first.exists() and second.exists():
        return os.path.samefile(first, second)
    return first.absolute().resolve() == second.absolute().resolve()


def _check_distinct_outputs(
    suite: Path,
    output: Path | None,
    export_md: Path | None,
    export_html: Path | None = None,
) -> None:
    """Exit before any task runs if a report would overwrite the suite or another report."""
    pairs: list[tuple[str, Path | None, str, Path]] = [
        ("--output", output, "--suite", suite),
        ("--export-md", export_md, "--suite", suite),
        ("--export-html", export_html, "--suite", suite),
    ]
    if output is not None and export_md is not None:
        pairs.append(("--export-md", export_md, "--output", output))
    if export_html is not None and output is not None:
        pairs.append(("--export-html", export_html, "--output", output))
    if export_html is not None and export_md is not None:
        pairs.append(("--export-html", export_html, "--export-md", export_md))
    for name, path, other_name, other in pairs:
        if path is not None and _same_file(path, other):
            console.print(
                f"[bold red]{name} must not be the same file as {other_name}:[/] "
                f"{escape(str(path))}"
            )
            raise typer.Exit(code=1)


@app.command()
def run(
    suite: Path = typer.Option(
        ..., "--suite", "-s", help="Path to benchmark suite file (YAML or JSON)."
    ),
    agent: str = typer.Option(
        "mock", "--agent", "-a", help="Agent adapter name or dotted python class path."
    ),
    output: Path | None = typer.Option(
        None, "--output", "-o", help="File path to save JSON report."
    ),
    export_md: Path | None = typer.Option(
        None, "--export-md", help="File path to export Markdown summary."
    ),
    export_html: Path | None = typer.Option(
        None,
        "--export-html",
        help="File path to export a self-contained HTML report with task traces.",
    ),
    concurrency: int = typer.Option(
        1,
        "--concurrency",
        "-c",
        min=1,
        help="Number of tasks to execute concurrently.",
    ),
    timeout: float | None = typer.Option(
        None,
        "--timeout",
        "-t",
        callback=_positive_timeout,
        help="Override task timeout in seconds.",
    ),
    retries: int | None = typer.Option(
        None, "--retries", "-r", min=0, help="Override max retry attempts."
    ),
    fail_fast: bool = typer.Option(
        False,
        "--fail-fast",
        help="Stop starting new tasks after the first failed task.",
    ),
    min_pass_rate: float | None = typer.Option(
        None,
        "--min-pass-rate",
        min=0,
        max=100,
        help=(
            "Exit 1 only if the suite pass rate (percent) is below this value, "
            "instead of when any task fails."
        ),
    ),
    verbose: bool = typer.Option(
        False, "--verbose", "-v", help="Show live execution event traces."
    ),
) -> None:
    """Run a benchmark suite against an agent adapter."""
    _check_distinct_outputs(suite, output, export_md, export_html)
    _check_output_path(output)
    _check_output_path(export_md)
    _check_output_path(export_html)

    try:
        task_suite = load_suite(suite)
    except ValidationError as e:
        console.print(
            "[bold red]Failed to load suite:[/] "
            f"{escape(describe_validation_error(suite, e))}"
        )
        raise typer.Exit(code=1) from e
    except Exception as e:
        console.print(f"[bold red]Failed to load suite:[/] {escape(str(e))}")
        raise typer.Exit(code=1) from e

    if timeout is not None:
        for t in task_suite.tasks:
            t.timeout_seconds = timeout

    if retries is not None:
        for t in task_suite.tasks:
            t.max_retries = retries

    try:
        agent_instance = get_adapter(agent)
    except Exception as e:
        console.print(
            f"[bold red]Failed to instantiate agent adapter '{escape(agent)}':[/] "
            f"{escape(str(e))}"
        )
        raise typer.Exit(code=1) from e

    console.print(
        f"[bold blue]AgentBench[/] Running suite '[bold cyan]{escape(task_suite.name)}[/]' "
        f"({len(task_suite.tasks)} tasks) against "
        f"'[bold green]{escape(agent_instance.name)}[/]'"
    )

    def _event_logger(ev: AgentEvent) -> None:
        if verbose:
            msg = ev.message or f"Event: {ev.event_type.value}"
            console.print(
                f"  [dim]• {ev.timestamp.strftime('%H:%M:%S')} "
                f"\\[{ev.event_type.value}][/dim] {escape(msg)}"
            )

    options = RunnerOptions(
        max_concurrency=concurrency,
        stop_on_first_failure=fail_fast,
        verbose=verbose,
    )
    runner = BenchmarkRunner(
        options=options, on_event=_event_logger if verbose else None
    )

    report = asyncio.run(runner.run_suite(task_suite, agent_instance))

    print_cli_report(report, console=console)

    try:
        if output:
            out_path = save_report_json(report, output)
            console.print(f"[bold green]Saved JSON report to:[/] {out_path}")

        if export_md:
            md_content = generate_markdown_report(report)
            export_md_path = Path(export_md)
            export_md_path.parent.mkdir(parents=True, exist_ok=True)
            with open(export_md_path, "w", encoding="utf-8") as f:
                f.write(md_content)
            console.print(f"[bold green]Saved Markdown summary to:[/] {export_md_path}")

        if export_html:
            export_html.parent.mkdir(parents=True, exist_ok=True)
            export_html.write_text(generate_html_report(report), encoding="utf-8")
            console.print(f"[bold green]Saved HTML report to:[/] {export_html}")
    except OSError as e:
        console.print(f"[bold red]Failed to write report:[/] {escape(str(e))}")
        raise typer.Exit(code=1) from e

    metrics = report.metrics
    if min_pass_rate is not None:
        if metrics.pass_rate < min_pass_rate:
            console.print(
                f"[bold red]Pass rate {metrics.pass_rate:g}% is below the "
                f"required {min_pass_rate:g}%.[/]"
            )
            raise typer.Exit(code=1)
        return
    if metrics.failed_tasks + metrics.timeout_tasks + metrics.error_tasks > 0:
        # Exit non-zero if any task failed, timed out or errored
        raise typer.Exit(code=1)


def _evaluator_problems(tasks: list[Task]) -> list[str]:
    """Problems that would make ``run`` fail to build a task's evaluators."""
    problems = []
    for task in tasks:
        try:
            build_evaluators_for_task(task)
        except Exception as exc:
            problems.append(f"task {task.id}: cannot build evaluators: {exc}")
            continue
        for cfg in task.evaluators:
            if cfg.type.lower() != "regex":
                continue
            pattern = cfg.options.get("pattern") or cfg.expected
            if pattern in (None, ""):
                continue
            try:
                re.compile(str(pattern))
            except re.error as exc:
                problems.append(f"task {task.id}: invalid regular expression: {exc}")
    return problems


@app.command()
def validate(
    suite: Path = typer.Argument(
        ..., help="Path to benchmark suite file (YAML or JSON) to validate."
    ),
) -> None:
    """Validate suite syntax, task schema, and evaluators without executing."""
    try:
        task_suite = load_suite(suite)
        problems = _evaluator_problems(task_suite.tasks)
        if problems:
            console.print("[bold red]Validation error:[/]")
            for problem in problems:
                console.print(f"  - {escape(problem)}")
            raise typer.Exit(code=1)
        console.print("[bold green]Suite is valid![/]")
        console.print(f"  Name: [bold]{escape(task_suite.name)}[/]")
        console.print(f"  Version: {escape(str(task_suite.version))}")
        console.print(f"  Tasks: {len(task_suite.tasks)}")
        for t in task_suite.tasks:
            eval_names = [e.type for e in t.evaluators] or (
                ["exact_match (default)"] if t.expected_output else ["none"]
            )
            console.print(
                f"    - [cyan]{escape(t.id)}[/]: {escape(t.name)} "
                f"(Evaluators: {escape(', '.join(eval_names))})"
            )
    except ValidationError as e:
        console.print(
            "[bold red]Validation error:[/] "
            f"{escape(describe_validation_error(suite, e))}"
        )
        raise typer.Exit(code=1) from e
    except typer.Exit:
        raise
    except Exception as e:
        console.print(f"[bold red]Validation error:[/] {escape(str(e))}")
        raise typer.Exit(code=1) from e


@app.command(name="list-adapters")
def list_adapters_cmd() -> None:
    """List all registered agent adapters."""
    table = Table(title="Registered Agent Adapters")
    table.add_column("Adapter Name", style="bold green")
    table.add_column("Type", style="cyan")

    for name in list_adapters():
        table.add_row(name, "Built-in / Registered")

    console.print(table)


@app.command(name="list-evaluators")
def list_evaluators_cmd() -> None:
    """List all available deterministic evaluator hooks."""
    table = Table(title="Available Evaluators")
    table.add_column("Evaluator Type", style="bold cyan")
    table.add_column("Description")

    descs = {
        "exact_match": "Strict or normalized equality check against expected output",
        "contains": "Check presence of target substring(s) or key phrases",
        "regex": "Regular expression pattern match",
        "json_schema": "JSON structural and field value verification",
        "numeric_tolerance": "Float comparison within absolute/relative epsilon",
        "tool_call_count": "Assert tool invocation counts (min, max, exact)",
        "tool_call_sequence": "Assert sequence of tool calls in execution trace",
        "tool_argument": "Verify tool call arguments match expectations",
        "custom": "Execute a user-defined custom Python evaluation callable",
    }

    for name in list_evaluators():
        table.add_row(name, descs.get(name, "Custom / Registered Evaluator"))

    console.print(table)


@app.command()
def report(
    report_file: Path = typer.Argument(
        ..., help="Path to saved JSON benchmark report."
    ),
    md: bool = typer.Option(
        False, "--md", help="Output as Markdown instead of terminal table."
    ),
    export_html: Path | None = typer.Option(
        None,
        "--export-html",
        help="Also write a self-contained HTML report with task traces to this file.",
    ),
) -> None:
    """Display an existing JSON benchmark report."""
    if export_html is not None:
        if _same_file(export_html, report_file):
            console.print(
                "[bold red]--export-html must not be the report file:[/] "
                f"{escape(str(export_html))}"
            )
            raise typer.Exit(code=1)
        _check_output_path(export_html)
    try:
        rep = load_report_json(report_file)
    except Exception as e:
        console.print(f"[bold red]Failed to load report:[/] {escape(str(e))}")
        raise typer.Exit(code=1) from e

    if md:
        console.print(generate_markdown_report(rep), markup=False, highlight=False)
    else:
        print_cli_report(rep, console=console)

    if export_html is not None:
        try:
            export_html.parent.mkdir(parents=True, exist_ok=True)
            export_html.write_text(generate_html_report(rep), encoding="utf-8")
        except OSError as e:
            console.print(f"[bold red]Failed to write report:[/] {escape(str(e))}")
            raise typer.Exit(code=1) from e
        console.print(f"[bold green]Saved HTML report to:[/] {export_html}")


@app.command()
def compare(
    baseline: Path = typer.Argument(..., help="Baseline JSON report."),
    candidate: Path = typer.Argument(..., help="Candidate JSON report."),
    max_pass_rate_drop: float = typer.Option(
        0.0,
        "--max-pass-rate-drop",
        help="Allowed drop of the pass rate, in percentage points (default 0).",
    ),
    max_score_drop: float | None = typer.Option(
        None,
        "--max-score-drop",
        help="Also fail if the average score (0..1) drops by more than this.",
    ),
    allow_missing_tasks: bool = typer.Option(
        False,
        "--allow-missing-tasks",
        help="Do not fail when a task that passed in the baseline is missing "
        "from the candidate.",
    ),
    export_md: Path | None = typer.Option(
        None, "--export-md", help="File path to export a Markdown summary."
    ),
) -> None:
    """Exit 1 if CANDIDATE is worse than BASELINE; list the tasks that changed."""
    if export_md is not None:
        for label, path in (("baseline", baseline), ("candidate", candidate)):
            if _same_file(export_md, path):
                console.print(
                    f"[bold red]--export-md must not be the {label} report:[/] "
                    f"{escape(str(export_md))}"
                )
                raise typer.Exit(code=1)
    _check_output_path(export_md)
    reports = []
    for label, path in (("baseline", baseline), ("candidate", candidate)):
        try:
            reports.append(load_report_json(path))
        except Exception as e:
            console.print(
                f"[bold red]Failed to load {label} report:[/] {escape(f'{path}: {e}')}"
            )
            raise typer.Exit(code=1) from e
    try:
        comparison = compare_reports(
            reports[0],
            reports[1],
            max_pass_rate_drop=max_pass_rate_drop,
            max_score_drop=max_score_drop,
            allow_missing_tasks=allow_missing_tasks,
        )
    except ValueError as e:
        console.print(f"[bold red]Invalid option:[/] {escape(str(e))}")
        raise typer.Exit(code=2) from e

    console.print(format_comparison(comparison), markup=False, highlight=False)
    if export_md:
        try:
            export_md.parent.mkdir(parents=True, exist_ok=True)
            export_md.write_text(generate_markdown_comparison(comparison), "utf-8")
        except OSError as e:
            console.print(f"[bold red]Failed to write report:[/] {escape(str(e))}")
            raise typer.Exit(code=1) from e
        console.print(f"[bold green]Saved Markdown summary to:[/] {export_md}")
    if comparison.regressed:
        raise typer.Exit(code=1)


def _init_failed(error: OSError) -> NoReturn:
    console.print(
        f"[bold red]Failed to initialize sample suite:[/] {escape(str(error))}"
    )
    raise typer.Exit(code=1) from error


@app.command()
def init(
    target_dir: Path = typer.Option(
        Path("."), "--dir", "-d", help="Directory to initialize sample suite."
    ),
) -> None:
    """Generate a starter benchmark suite YAML file and directory structure."""
    sample_suite_file = target_dir / "sample_suite.yaml"
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        _init_failed(e)

    if sample_suite_file.is_dir():
        _init_failed(IsADirectoryError(f"{sample_suite_file} is a directory"))

    if sample_suite_file.exists():
        console.print(
            f"[yellow]File {sample_suite_file} already exists. Skipping creation.[/yellow]"
        )
        return

    sample_suite = TaskSuite(
        name="starter-suite",
        version="1.0",
        description="A starter benchmark suite showcasing deterministic evaluations and tool-calling checks.",
        tasks=[
            Task(
                id="task-math-01",
                name="Basic Arithmetic",
                prompt="Calculate the sum of 124 and 568.",
                expected_output="692",
                evaluators=[
                    EvaluatorConfig(type="exact_match", expected="692"),
                ],
            ),
            Task(
                id="task-tool-01",
                name="Weather Query with Tool Use",
                prompt="What is the weather in Berlin?",
                tools=[
                    ToolDefinition(
                        name="get_weather",
                        description="Fetch real-time weather information for a city",
                        parameters={
                            "city": ToolParameter(type="string", required=True)
                        },
                        mock_response={
                            "city": "Berlin",
                            "temperature": 18,
                            "condition": "Sunny",
                        },
                    )
                ],
                evaluators=[
                    EvaluatorConfig(
                        type="tool_call_count",
                        options={"tool_name": "get_weather", "min_calls": 1},
                    ),
                    EvaluatorConfig(
                        type="contains",
                        expected=["Berlin", "Sunny"],
                    ),
                ],
            ),
            Task(
                id="task-json-01",
                name="Structured JSON Output",
                prompt="Extract user details: Alice, age 30, city London",
                evaluators=[
                    EvaluatorConfig(
                        type="json_schema",
                        expected={"name": "Alice", "age": 30, "city": "London"},
                    )
                ],
            ),
        ],
    )

    try:
        save_suite(sample_suite, sample_suite_file)
    except OSError as e:
        _init_failed(e)
    console.print(f"[bold green]Initialized sample suite:[/] {sample_suite_file}")
    console.print("Run it with:")
    console.print(
        f"  [cyan]agentbench run --suite {sample_suite_file} --agent mock[/cyan]"
    )


@app.command()
def version() -> None:
    """Show AgentBench version."""
    console.print(f"AgentBench version: [bold green]{__version__}[/]")


if __name__ == "__main__":
    app()
