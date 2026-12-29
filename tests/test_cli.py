"""Integration tests for Typer CLI commands."""

import json
import tempfile
from pathlib import Path

import pytest
from typer.testing import CliRunner

from agentbench.adapters.mock import MockAgent
from agentbench.adapters.registry import _ADAPTER_REGISTRY
from agentbench.cli import app
from agentbench.loader import save_suite
from agentbench.models.task import EvaluatorConfig, Task, TaskSuite

runner = CliRunner()


def test_cli_version():
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert "AgentBench version" in result.stdout


def test_cli_version_flag():
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert result.stdout == runner.invoke(app, ["version"]).stdout


def test_cli_list_commands():
    res_adapters = runner.invoke(app, ["list-adapters"])
    assert res_adapters.exit_code == 0
    assert "mock" in res_adapters.stdout

    res_evals = runner.invoke(app, ["list-evaluators"])
    assert res_evals.exit_code == 0
    assert "exact_match" in res_evals.stdout


def test_cli_init_and_validate():
    with tempfile.TemporaryDirectory() as tmpdir:
        res_init = runner.invoke(app, ["init", "--dir", tmpdir])
        assert res_init.exit_code == 0

        suite_path = Path(tmpdir) / "sample_suite.yaml"
        assert suite_path.exists()

        res_validate = runner.invoke(app, ["validate", str(suite_path)])
        assert res_validate.exit_code == 0
        assert "Suite is valid!" in res_validate.stdout


def test_cli_run_suite():
    with tempfile.TemporaryDirectory() as tmpdir:
        suite = TaskSuite(
            name="CLI Test Suite",
            tasks=[
                Task(
                    id="t1",
                    name="CLI Task 1",
                    prompt="echo: Hello",
                    expected_output="Hello",
                    evaluators=[EvaluatorConfig(type="exact_match", expected="Hello")],
                )
            ],
        )
        suite_path = Path(tmpdir) / "test_suite.yaml"
        save_suite(suite, suite_path)
        out_json = Path(tmpdir) / "report.json"
        out_md = Path(tmpdir) / "report.md"

        res_run = runner.invoke(
            app,
            [
                "run",
                "--suite",
                str(suite_path),
                "--agent",
                "scripted",
                "--output",
                str(out_json),
                "--export-md",
                str(out_md),
            ],
        )

        assert res_run.exit_code == 0
        assert out_json.exists()
        assert out_md.exists()

        # Test viewing saved report
        res_report = runner.invoke(app, ["report", str(out_json)])
        assert res_report.exit_code == 0
        assert "AgentBench Execution Summary" in res_report.stdout


def _write_suite(directory: Path) -> Path:
    suite = TaskSuite(
        name="Option Suite",
        tasks=[
            Task(
                id="t1",
                name="Task 1",
                prompt="echo: Hello",
                evaluators=[EvaluatorConfig(type="exact_match", expected="Hello")],
            )
        ],
    )
    path = directory / "suite.yaml"
    save_suite(suite, path)
    return path


@pytest.mark.parametrize(
    "option",
    [
        ["--concurrency", "0"],
        ["--concurrency", "-2"],
        ["--timeout", "0"],
        ["--timeout", "-5"],
        ["--retries", "-1"],
    ],
)
def test_cli_run_rejects_invalid_numeric_options(tmp_path, option):
    suite_path = _write_suite(tmp_path)

    result = runner.invoke(
        app, ["run", "--suite", str(suite_path), "--agent", "scripted", *option]
    )

    assert result.exit_code == 2
    assert "Running suite" not in result.output


def test_cli_run_accepts_zero_retries(tmp_path):
    suite_path = _write_suite(tmp_path)

    result = runner.invoke(
        app,
        ["run", "-s", str(suite_path), "-a", "scripted", "--retries", "0"],
    )

    assert result.exit_code == 0


@pytest.mark.parametrize("flag", ["--output", "--export-md"])
def test_cli_run_reports_unwritable_output(tmp_path, flag):
    suite_path = _write_suite(tmp_path)
    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory", encoding="utf-8")

    result = runner.invoke(
        app,
        ["run", "-s", str(suite_path), "-a", "scripted", flag, str(blocker / "r.out")],
    )

    assert result.exit_code == 1
    assert "Failed to write report" in result.output
    assert not isinstance(result.exception, OSError)


def test_cli_run_fail_fast_skips_tasks_after_first_failure(tmp_path):
    suite = TaskSuite(
        name="Fail Fast Suite",
        tasks=[
            Task(
                id=f"t{i}",
                name=f"Task {i}",
                prompt="echo: nope",
                evaluators=[EvaluatorConfig(type="exact_match", expected="Hello")],
            )
            for i in range(1, 4)
        ],
    )
    suite_path = tmp_path / "suite.yaml"
    save_suite(suite, suite_path)
    out_json = tmp_path / "report.json"

    result = runner.invoke(
        app,
        [
            "run",
            "-s",
            str(suite_path),
            "-a",
            "scripted",
            "--fail-fast",
            "-o",
            str(out_json),
        ],
    )

    assert result.exit_code == 1
    report = json.loads(out_json.read_text(encoding="utf-8"))
    assert [r["task_id"] for r in report["results"]] == ["t1"]


def test_cli_run_fails_cleanly_for_missing_suite(tmp_path):
    result = runner.invoke(app, ["run", "-s", str(tmp_path / "missing.yaml")])

    assert result.exit_code == 1
    assert "Failed to load suite" in result.output
    assert "Traceback" not in result.output


def test_cli_run_fails_cleanly_for_unknown_agent(tmp_path):
    suite_path = _write_suite(tmp_path)

    result = runner.invoke(
        app, ["run", "-s", str(suite_path), "-a", "no_such_module.NoAgent"]
    )

    assert result.exit_code == 1
    assert "Failed to instantiate agent adapter" in result.output


def test_cli_run_verbose_prints_events(tmp_path):
    suite_path = _write_suite(tmp_path)

    result = runner.invoke(app, ["run", "-s", str(suite_path), "-a", "scripted", "-v"])

    assert result.exit_code == 0
    assert "[task_start]" in result.output


def test_cli_validate_rejects_invalid_suite(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("name: broken\ntasks: not-a-list\n", encoding="utf-8")

    result = runner.invoke(app, ["validate", str(bad)])

    assert result.exit_code == 1
    assert "Validation error" in result.output


def test_cli_init_does_not_overwrite_existing_suite(tmp_path):
    existing = tmp_path / "sample_suite.yaml"
    existing.write_text("keep: me\n", encoding="utf-8")

    result = runner.invoke(app, ["init", "--dir", str(tmp_path)])

    assert result.exit_code == 0
    assert "already exists" in result.output
    assert existing.read_text(encoding="utf-8") == "keep: me\n"


def test_cli_report_renders_saved_report_as_table_and_markdown(tmp_path):
    suite_path = _write_suite(tmp_path)
    out_json = tmp_path / "report.json"
    run_result = runner.invoke(
        app, ["run", "-s", str(suite_path), "-a", "scripted", "-o", str(out_json)]
    )
    assert run_result.exit_code == 0

    table = runner.invoke(app, ["report", str(out_json)])
    markdown = runner.invoke(app, ["report", str(out_json), "--md"])

    assert table.exit_code == 0
    assert "Task 1" in table.output
    assert markdown.exit_code == 0
    assert "Option Suite" in markdown.output


def test_cli_report_fails_cleanly_for_unreadable_report(tmp_path):
    broken = tmp_path / "report.json"
    broken.write_text("{not json", encoding="utf-8")

    result = runner.invoke(app, ["report", str(broken)])

    assert result.exit_code == 1
    assert "Failed to load report" in result.output


def test_cli_run_survives_markup_like_text_in_task_errors(tmp_path):
    suite = TaskSuite(
        name="Brackets [/x]",
        tasks=[
            Task(
                id="t1",
                name="Task [bold]",
                prompt="echo: nope",
                expected_output="ok",
                evaluators=[EvaluatorConfig(type="exact_match", expected="ok")],
            )
        ],
    )
    suite_path = tmp_path / "suite.yaml"
    save_suite(suite, suite_path)

    result = runner.invoke(app, ["run", "-s", str(suite_path), "-a", "scripted", "-v"])

    assert result.exit_code == 1  # the task fails; the report must still render
    assert "Traceback" not in result.output
    assert "Brackets [/x]" in result.output


class _SlowAgent(MockAgent):
    def __init__(self, **kwargs):
        super().__init__(name="slow", delay_seconds=1.0, **kwargs)


class _BrokenAgent(MockAgent):
    def __init__(self, **kwargs):
        super().__init__(name="broken", simulate_error="boom", **kwargs)


@pytest.mark.parametrize(
    ("agent_cls", "extra_args"),
    [(_SlowAgent, ["--timeout", "0.05"]), (_BrokenAgent, [])],
    ids=["timeout", "error"],
)
def test_cli_run_exits_nonzero_on_timeout_or_error(
    tmp_path, monkeypatch, agent_cls, extra_args
):
    monkeypatch.setitem(_ADAPTER_REGISTRY, "flaky", agent_cls)
    suite_path = _write_suite(tmp_path)

    result = runner.invoke(
        app,
        ["run", "-s", str(suite_path), "-a", "flaky", "--retries", "0", *extra_args],
    )

    assert result.exit_code == 1


def _write_half_passing_suite(tmp_path):
    suite = TaskSuite(
        name="Half Suite",
        tasks=[
            Task(
                id=task_id,
                name=task_id,
                prompt=f"echo: {expected}",
                evaluators=[EvaluatorConfig(type="exact_match", expected="ok")],
            )
            for task_id, expected in (("pass", "ok"), ("fail", "nope"))
        ],
    )
    suite_path = tmp_path / "half.yaml"
    save_suite(suite, suite_path)
    return suite_path


def test_cli_run_min_pass_rate_met_exits_zero_despite_failures(tmp_path):
    suite_path = _write_half_passing_suite(tmp_path)

    result = runner.invoke(
        app,
        ["run", "-s", str(suite_path), "-a", "scripted", "--min-pass-rate", "50"],
    )

    assert result.exit_code == 0, result.output


def test_cli_run_min_pass_rate_not_met_exits_one(tmp_path):
    suite_path = _write_half_passing_suite(tmp_path)

    result = runner.invoke(
        app,
        ["run", "-s", str(suite_path), "-a", "scripted", "--min-pass-rate", "51"],
    )

    assert result.exit_code == 1
    assert "below the required 51" in result.output


@pytest.mark.parametrize("value", ["-1", "100.5"])
def test_cli_run_min_pass_rate_rejects_out_of_range(tmp_path, value):
    suite_path = _write_half_passing_suite(tmp_path)

    result = runner.invoke(
        app, ["run", "-s", str(suite_path), "--min-pass-rate", value]
    )

    assert result.exit_code == 2


@pytest.mark.parametrize("flag", ["--output", "--export-md"])
def test_cli_run_rejects_unwritable_output_before_running(tmp_path, flag):
    suite_path = _write_suite(tmp_path)
    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory", encoding="utf-8")

    result = runner.invoke(
        app,
        ["run", "-s", str(suite_path), "-a", "scripted", flag, str(blocker / "r.out")],
    )

    assert result.exit_code == 1
    assert "Failed to write report" in result.output
    assert "Running suite" not in result.output


@pytest.mark.parametrize("flag", ["--output", "--export-md"])
def test_cli_run_rejects_directory_as_output_before_running(tmp_path, flag):
    suite_path = _write_suite(tmp_path)

    result = runner.invoke(
        app, ["run", "-s", str(suite_path), "-a", "scripted", flag, str(tmp_path)]
    )

    assert result.exit_code == 1
    assert "is a directory" in result.output
    assert "Running suite" not in result.output


def test_cli_run_accepts_output_in_missing_directory(tmp_path):
    suite_path = _write_suite(tmp_path)
    out = tmp_path / "new" / "deeper" / "report.json"

    result = runner.invoke(
        app, ["run", "-s", str(suite_path), "-a", "scripted", "--output", str(out)]
    )

    assert result.exit_code == 0, result.output
    assert out.is_file()


def test_cli_run_preflight_creates_nothing_when_it_fails(tmp_path):
    suite_path = _write_suite(tmp_path)
    missing = tmp_path / "newdir" / "r.json"

    result = runner.invoke(
        app,
        [
            "run",
            "-s",
            str(suite_path),
            "-a",
            "scripted",
            "--output",
            str(missing),
            "--export-md",
            str(tmp_path),
        ],
    )

    assert result.exit_code == 1
    assert not missing.parent.exists()


@pytest.mark.parametrize("flag", ["--output", "--export-md"])
def test_cli_run_refuses_report_that_is_the_suite(tmp_path, flag):
    suite_path = _write_suite(tmp_path)
    before = suite_path.read_text(encoding="utf-8")

    result = runner.invoke(
        app, ["run", "-s", str(suite_path), "-a", "scripted", flag, str(suite_path)]
    )

    assert result.exit_code == 1
    assert f"{flag} must not be the same file as --suite" in result.output
    assert "Running suite" not in result.output
    assert suite_path.read_text(encoding="utf-8") == before


def test_cli_run_refuses_suite_given_by_another_spelling(tmp_path):
    suite_path = _write_suite(tmp_path)
    (tmp_path / "sub").mkdir()
    respelled = tmp_path / "sub" / ".." / suite_path.name

    result = runner.invoke(
        app,
        ["run", "-s", str(suite_path), "-a", "scripted", "-o", str(respelled)],
    )

    assert result.exit_code == 1
    assert "must not be the same file as --suite" in result.output


def test_cli_run_refuses_both_reports_at_one_path(tmp_path):
    suite_path = _write_suite(tmp_path)
    report = tmp_path / "report.out"

    result = runner.invoke(
        app,
        ["run", "-s", str(suite_path), "-a", "scripted"]
        + ["--output", str(report), "--export-md", str(report)],
    )

    assert result.exit_code == 1
    assert "--export-md must not be the same file as --output" in result.output
    assert not report.exists()


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("name: empty\ntasks: []\n", "suite has no tasks"),
        (
            "name: dup\ntasks:\n"
            "  - {id: a, name: A, prompt: 'echo: 1'}\n"
            "  - {id: a, name: B, prompt: 'echo: 2'}\n",
            "duplicate task ids",
        ),
    ],
)
def test_cli_validate_and_run_reject_unusable_suites(tmp_path, content, message):
    suite = tmp_path / "suite.yaml"
    suite.write_text(content, encoding="utf-8")

    validated = runner.invoke(app, ["validate", str(suite)])
    ran = runner.invoke(app, ["run", "-s", str(suite), "-a", "scripted"])

    assert validated.exit_code == 1
    # The message now follows the file path, so Rich may wrap it across lines.
    assert message in " ".join(validated.output.split())
    assert ran.exit_code == 1
    assert "0/0" not in ran.output


def test_cli_init_reports_target_that_is_a_file(tmp_path):
    target = tmp_path / "not-a-dir"
    target.write_text("x", encoding="utf-8")

    result = runner.invoke(app, ["init", "--dir", str(target)])

    assert result.exit_code == 1
    assert "Failed to initialize sample suite" in result.output
    assert "Traceback" not in result.output
    assert isinstance(result.exception, SystemExit)


def test_cli_init_reports_directory_in_place_of_suite_file(tmp_path):
    (tmp_path / "sample_suite.yaml").mkdir()

    result = runner.invoke(app, ["init", "--dir", str(tmp_path)])

    assert result.exit_code == 1
    assert "is a directory" in result.output
    assert "Skipping" not in result.output


def test_cli_init_reports_unwritable_suite_file(tmp_path, monkeypatch):
    def deny(*_args, **_kwargs):
        raise PermissionError(13, "Permission denied", "sample_suite.yaml")

    monkeypatch.setattr("agentbench.cli.save_suite", deny)

    result = runner.invoke(app, ["init", "--dir", str(tmp_path)])

    assert result.exit_code == 1
    assert "Failed to initialize sample suite" in result.output
    assert "Permission denied" in result.output


def test_cli_run_saves_report_when_agent_output_is_not_json_serializable(
    tmp_path, monkeypatch
):
    class OpaqueAgent(MockAgent):
        async def run(self, task, context):
            response = await super().run(task, context)
            response.metadata["handle"] = object()
            response.output = object()
            return response

    monkeypatch.setitem(_ADAPTER_REGISTRY, "opaque", OpaqueAgent)
    suite_path = _write_suite(tmp_path)
    out = tmp_path / "report.json"
    md = tmp_path / "report.md"

    result = runner.invoke(
        app,
        [
            "run",
            "-s",
            str(suite_path),
            "-a",
            "opaque",
            "--retries",
            "0",
            "-o",
            str(out),
            "--export-md",
            str(md),
        ],
    )

    assert result.exit_code in (0, 1), result.output
    assert "Traceback" not in result.output
    assert (
        "object object at"
        in json.loads(out.read_text(encoding="utf-8"))["results"][0]["output"]
    )
    assert md.is_file()


def test_cli_validate_and_run_report_schema_errors_in_one_line_naming_the_file(
    tmp_path,
):
    suite = tmp_path / "suite.yaml"
    suite.write_text("tasks: [1]\n", encoding="utf-8")

    for args in (["validate", str(suite)], ["run", "-s", str(suite), "-a", "scripted"]):
        result = runner.invoke(app, args)
        text = " ".join(result.output.split())

        assert result.exit_code == 1
        assert f"{suite}: name: Field required; tasks[0]:" in text
        assert "errors.pydantic.dev" not in text
        assert "validation error for TaskSuite" not in text


def _saved_report(tmp_path: Path, name: str, outcomes: dict[str, bool], **kw) -> Path:
    from agentbench.models.report import BenchmarkReport
    from agentbench.models.result import RunStatus, TaskRunResult
    from agentbench.reporting.json_report import save_report_json

    results = [
        TaskRunResult(
            task_id=task_id,
            task_name=task_id,
            agent_name="a",
            status=RunStatus.SUCCESS if ok else RunStatus.FAILURE,
            passed=ok,
            overall_score=1.0 if ok else 0.0,
        )
        for task_id, ok in outcomes.items()
    ]
    report = BenchmarkReport.from_results(kw.get("suite", "s"), "a", results)
    return save_report_json(report, tmp_path / name)


def test_cli_compare_passes_for_identical_reports(tmp_path):
    base = _saved_report(tmp_path, "b.json", {"t1": True, "t2": True})

    result = runner.invoke(app, ["compare", str(base), str(base)])

    assert result.exit_code == 0, result.output
    assert "PASS" in result.output


def test_cli_compare_fails_on_a_regression_and_names_the_task(tmp_path):
    base = _saved_report(tmp_path, "b.json", {"t1": True, "t2": True})
    cand = _saved_report(tmp_path, "c.json", {"t1": True, "t2": False})

    result = runner.invoke(app, ["compare", str(base), str(cand)])

    assert result.exit_code == 1
    assert "FAIL" in result.output
    assert "Newly failing (1): t2" in result.output
    allowed = runner.invoke(
        app, ["compare", str(base), str(cand), "--max-pass-rate-drop", "50"]
    )
    assert allowed.exit_code == 0


def test_cli_compare_max_score_drop_gates(tmp_path):
    base = _saved_report(tmp_path, "b.json", {"t1": True})
    cand = _saved_report(tmp_path, "c.json", {"t1": False})

    result = runner.invoke(
        app,
        ["compare", str(base), str(cand)]
        + ["--max-pass-rate-drop", "100", "--max-score-drop", "0.5"],
    )

    assert result.exit_code == 1


def test_cli_compare_rejects_invalid_threshold(tmp_path):
    base = _saved_report(tmp_path, "b.json", {"t1": True})

    result = runner.invoke(
        app, ["compare", str(base), str(base), "--max-pass-rate-drop", "-1"]
    )

    assert result.exit_code == 2
    assert "max pass rate drop" in result.output


def test_cli_compare_names_a_report_that_cannot_be_loaded(tmp_path):
    base = _saved_report(tmp_path, "b.json", {"t1": True})
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")

    missing = runner.invoke(app, ["compare", str(base), str(tmp_path / "nope.json")])
    invalid = runner.invoke(app, ["compare", str(broken), str(base)])

    assert missing.exit_code == invalid.exit_code == 1
    assert "Failed to load candidate report" in missing.output
    assert "nope.json" in missing.output
    assert "Failed to load baseline report" in invalid.output


def test_cli_compare_exports_markdown(tmp_path):
    base = _saved_report(tmp_path, "b.json", {"t1": True}, suite="one")
    cand = _saved_report(tmp_path, "c.json", {"t1": False}, suite="two")
    out = tmp_path / "out" / "cmp.md"

    result = runner.invoke(
        app, ["compare", str(base), str(cand), "--export-md", str(out)]
    )

    assert result.exit_code == 1
    text = out.read_text(encoding="utf-8")
    assert "❌ **Regression**" in text
    assert "suite names differ" in text


def test_cli_compare_refuses_to_overwrite_an_input_report(tmp_path):
    base = _saved_report(tmp_path, "b.json", {"t1": True})
    before = base.read_text(encoding="utf-8")

    result = runner.invoke(
        app, ["compare", str(base), str(base), "--export-md", str(base)]
    )

    assert result.exit_code == 1
    assert "--export-md must not be the baseline report" in result.output
    assert base.read_text(encoding="utf-8") == before


def test_cli_compare_reports_an_unwritable_export_path(tmp_path):
    base = _saved_report(tmp_path, "b.json", {"t1": True})

    result = runner.invoke(
        app, ["compare", str(base), str(base), "--export-md", str(tmp_path)]
    )

    assert result.exit_code == 1
    assert "is a directory" in result.output


def test_cli_run_and_report_write_html_report(tmp_path):
    suite_path = _write_suite(tmp_path)
    out_json = tmp_path / "report.json"
    run_html = tmp_path / "out" / "run.html"
    run_result = runner.invoke(
        app,
        [
            "run",
            "-s",
            str(suite_path),
            "-a",
            "scripted",
            "-o",
            str(out_json),
            "--export-html",
            str(run_html),
        ],
    )
    assert run_result.exit_code == 0
    assert "Saved HTML report" in run_result.output
    assert run_html.read_text(encoding="utf-8").startswith("<!DOCTYPE html>")

    report_html = tmp_path / "report.html"
    result = runner.invoke(
        app, ["report", str(out_json), "--export-html", str(report_html)]
    )
    assert result.exit_code == 0
    assert "Task 1" in report_html.read_text(encoding="utf-8")


def test_cli_export_html_must_not_overwrite_inputs_or_other_reports(tmp_path):
    suite_path = _write_suite(tmp_path)
    out_json = tmp_path / "report.json"
    out_md = tmp_path / "report.md"
    for args, expected in (
        (["--export-html", str(suite_path)], "--suite"),
        (["-o", str(out_json), "--export-html", str(out_json)], "--output"),
        (["--export-md", str(out_md), "--export-html", str(out_md)], "--export-md"),
    ):
        result = runner.invoke(app, ["run", "-s", str(suite_path), "-a", "mock", *args])
        assert result.exit_code == 1
        assert "must not be the same file as" in result.output
        assert expected in result.output

    saved = runner.invoke(
        app, ["run", "-s", str(suite_path), "-a", "scripted", "-o", str(out_json)]
    )
    assert saved.exit_code == 0
    before = out_json.read_text(encoding="utf-8")
    clash = runner.invoke(
        app, ["report", str(out_json), "--export-html", str(out_json)]
    )
    assert clash.exit_code == 1
    assert "must not be the report file" in clash.output
    assert out_json.read_text(encoding="utf-8") == before


def test_cli_report_export_html_reports_write_errors(tmp_path):
    suite_path = _write_suite(tmp_path)
    out_json = tmp_path / "report.json"
    runner.invoke(
        app, ["run", "-s", str(suite_path), "-a", "scripted", "-o", str(out_json)]
    )
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")

    result = runner.invoke(
        app, ["report", str(out_json), "--export-html", str(blocker / "r.html")]
    )
    assert result.exit_code == 1


@pytest.mark.parametrize(
    ("evaluator", "message"),
    [
        ("{type: no_such_eval}", "Unknown evaluator type: 'no_such_eval'"),
        ("{type: regex, expected: '(['}", "invalid regular expression"),
        (
            "{type: regex, options: {pattern: '(['}}",
            "invalid regular expression",
        ),
    ],
)
def test_cli_validate_rejects_evaluators_that_run_cannot_build(
    tmp_path, evaluator, message
):
    suite = tmp_path / "suite.yaml"
    suite.write_text(
        "name: s\nversion: '1'\ntasks:\n"
        f"  - {{id: t1, name: T, prompt: p, evaluators: [{evaluator}]}}\n",
        encoding="utf-8",
    )

    result = runner.invoke(app, ["validate", str(suite)])

    assert result.exit_code == 1
    assert "Suite is valid!" not in result.output
    assert "task t1" in result.output
    assert message in " ".join(result.output.split())


def test_cli_validate_accepts_valid_regex_evaluator(tmp_path):
    suite = tmp_path / "suite.yaml"
    suite.write_text(
        "name: s\nversion: '1'\ntasks:\n"
        "  - {id: t1, name: T, prompt: p, evaluators: [{type: regex, expected: 'a+'}]}\n",
        encoding="utf-8",
    )

    result = runner.invoke(app, ["validate", str(suite)])

    assert result.exit_code == 0
    assert "Suite is valid!" in result.output


def test_cli_compare_fails_on_missing_task_unless_allowed(tmp_path):
    from agentbench.models.report import BenchmarkReport
    from agentbench.models.result import RunStatus, TaskRunResult
    from agentbench.reporting.json_report import save_report_json

    def make(ids):
        results = [
            TaskRunResult(
                task_id=t,
                task_name=t,
                agent_name="a",
                status=RunStatus.SUCCESS,
                passed=True,
                overall_score=1.0,
            )
            for t in ids
        ]
        return BenchmarkReport.from_results("s", "a", results)

    base, cand = tmp_path / "base.json", tmp_path / "cand.json"
    save_report_json(make(["t1", "t2"]), base)
    save_report_json(make(["t1"]), cand)

    failed = runner.invoke(app, ["compare", str(base), str(cand)])
    allowed = runner.invoke(
        app, ["compare", str(base), str(cand), "--allow-missing-tasks"]
    )

    assert failed.exit_code == 1
    assert "t2" in failed.output
    assert allowed.exit_code == 0
