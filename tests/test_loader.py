"""Tests for suite file formats, round trips, and invalid input."""

import json

import pytest
import yaml
from pydantic import ValidationError

from agentbench.loader import (
    SuiteFileError,
    describe_validation_error,
    load_suite,
    save_suite,
)
from agentbench.models.task import TaskSuite


@pytest.fixture
def suite_data():
    return {
        "name": "Multilingual suite 🌍",
        "version": "2.0",
        "description": "Unicode and nested configuration",
        "default_timeout_seconds": 12.5,
        "default_max_retries": 0,
        "metadata": {"language": "日本語"},
        "tasks": [
            {
                "id": "weather-01",
                "name": "Weather lookup",
                "prompt": "Fetch the weather for Zürich",
                "tools": [
                    {
                        "name": "get_weather",
                        "description": "Retrieve weather by city",
                        "parameters": {"city": {"type": "string", "required": True}},
                        "mock_response": {"city": "Zürich", "temperature": 8},
                    }
                ],
                "evaluators": [
                    {
                        "type": "tool_argument",
                        "options": {
                            "tool_name": "get_weather",
                            "expected_args": {"city": "Zürich"},
                        },
                    }
                ],
                "expected_output": {"city": "Zürich", "temperature": 8},
                "timeout_seconds": 5.5,
                "max_retries": 0,
                "metadata": {"tags": ["weather", "unicode"], "enabled": True},
            }
        ],
    }


@pytest.mark.parametrize(
    ("filename", "serialize"),
    [
        ("suite.yaml", yaml.safe_dump),
        ("suite.yml", yaml.safe_dump),
        ("suite.YAML", yaml.safe_dump),
        ("suite.json", json.dumps),
        ("suite.JSON", json.dumps),
        ("yaml_suite", yaml.safe_dump),
        ("json_suite", json.dumps),
        ("yaml_suite.txt", yaml.safe_dump),
        ("json_suite.txt", json.dumps),
    ],
)
def test_load_suite_supported_formats(tmp_path, suite_data, filename, serialize):
    path = tmp_path / filename
    path.write_text(serialize(suite_data), encoding="utf-8")

    assert load_suite(str(path)) == TaskSuite.model_validate(suite_data)


@pytest.mark.parametrize(
    ("filename", "serialize"),
    [("suite.yaml", yaml.safe_dump), ("suite.json", json.dumps), ("suite", json.dumps)],
)
def test_load_suite_accepts_utf8_bom(tmp_path, suite_data, filename, serialize):
    path = tmp_path / filename
    path.write_bytes(b"\xef\xbb\xbf" + serialize(suite_data).encode("utf-8"))

    assert load_suite(path) == TaskSuite.model_validate(suite_data)


@pytest.mark.parametrize("suffix", [".yaml", ".yml", ".YAML", ".json", ".JSON", ""])
def test_save_suite_round_trip(tmp_path, suite_data, suffix):
    suite = TaskSuite.model_validate(suite_data)
    path = tmp_path / "nested" / "output" / f"suite{suffix}"

    assert save_suite(suite, path) == path
    content = path.read_text(encoding="utf-8")
    assert "Zürich" in content
    assert "日本語" in content
    if suffix.lower() in (".yaml", ".yml"):
        saved_data = yaml.safe_load(content)
    else:
        saved_data = json.loads(content)
    assert saved_data == suite.model_dump(exclude_none=True)
    assert "description" not in saved_data["tasks"][0]
    assert load_suite(path) == suite


@pytest.mark.parametrize("content", ["", "null", "[]", '"not a suite"', "42"])
def test_load_suite_rejects_non_mapping_root(tmp_path, content):
    path = tmp_path / "invalid.yaml"
    path.write_text(content, encoding="utf-8")

    with pytest.raises(ValueError, match="Root must be a dictionary"):
        load_suite(path)


@pytest.mark.parametrize(
    ("suffix", "content", "error"),
    [
        (".yaml", "tasks: [", SuiteFileError),
        (".json", '{"tasks": [', SuiteFileError),
    ],
)
def test_load_suite_rejects_malformed_content(tmp_path, suffix, content, error):
    path = tmp_path / f"invalid{suffix}"
    path.write_text(content, encoding="utf-8")

    with pytest.raises(error):
        load_suite(path)


def test_load_suite_validates_nested_tasks(tmp_path, suite_data):
    del suite_data["tasks"][0]["prompt"]
    path = tmp_path / "invalid.json"
    path.write_text(json.dumps(suite_data), encoding="utf-8")

    with pytest.raises(ValidationError) as exc_info:
        load_suite(path)

    assert exc_info.value.errors()[0]["loc"] == ("tasks", 0, "prompt")
    assert exc_info.value.errors()[0]["type"] == "missing"


def _write_yaml(tmp_path, text):
    path = tmp_path / "suite.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_tasks_inherit_suite_defaults(tmp_path):
    path = _write_yaml(
        tmp_path,
        "name: s\n"
        "default_timeout_seconds: 120\n"
        "default_max_retries: 3\n"
        "tasks:\n"
        "  - {id: a, name: A, prompt: p}\n",
    )

    task = load_suite(path).tasks[0]

    assert task.timeout_seconds == 120
    assert task.max_retries == 3


def test_explicit_task_values_beat_suite_defaults(tmp_path):
    path = _write_yaml(
        tmp_path,
        "name: s\n"
        "default_timeout_seconds: 120\n"
        "default_max_retries: 3\n"
        "tasks:\n"
        "  - {id: a, name: A, prompt: p, timeout_seconds: 5, max_retries: 1}\n"
        "  - {id: b, name: B, prompt: p, timeout_seconds: 30.0}\n",
    )

    first, second = load_suite(path).tasks

    assert (first.timeout_seconds, first.max_retries) == (5, 1)
    # An explicit value equal to the model default is still explicit.
    assert (second.timeout_seconds, second.max_retries) == (30.0, 3)


def test_suite_without_defaults_keeps_task_defaults(tmp_path):
    path = _write_yaml(tmp_path, "name: s\ntasks:\n  - {id: a, name: A, prompt: p}\n")

    task = load_suite(path).tasks[0]

    assert (task.timeout_seconds, task.max_retries) == (30.0, 1)


def test_suite_rejects_duplicate_task_ids():
    task = {"id": "a", "name": "A", "prompt": "echo: 1"}
    tasks = [task, {**task, "name": "B"}, {"id": "b", "name": "C", "prompt": "x"}]
    tasks += [{"id": "b", "name": "D", "prompt": "y"}]

    with pytest.raises(ValidationError, match="duplicate task ids: 'a', 'b'"):
        TaskSuite.model_validate({"name": "dup", "tasks": tasks})


def test_suite_rejects_empty_task_list():
    with pytest.raises(ValidationError, match="suite has no tasks"):
        TaskSuite.model_validate({"name": "empty", "tasks": []})
    with pytest.raises(ValidationError, match="suite has no tasks"):
        TaskSuite.model_validate({"name": "missing"})


def test_load_suite_rejects_duplicate_ids_from_yaml(tmp_path):
    path = tmp_path / "dup.yaml"
    path.write_text(
        "name: dup\ntasks:\n"
        "  - {id: a, name: A, prompt: 'echo: 1'}\n"
        "  - {id: a, name: B, prompt: 'echo: 2'}\n",
        encoding="utf-8",
    )

    with pytest.raises(ValidationError, match="duplicate task ids: 'a'"):
        load_suite(path)


@pytest.mark.parametrize(
    "task_extra",
    [
        {"timeout_seconds": -5},
        {"timeout_seconds": 0},
        {"timeout_seconds": float("nan")},
        {"timeout_seconds": float("inf")},
        {"max_retries": -1},
        {"evaluators": [{"type": "exact_match", "weight": float("inf")}]},
        {"evaluators": [{"type": "exact_match", "weight": -1}]},
    ],
)
def test_invalid_task_limits_and_weights_are_rejected(task_extra):
    task = {"id": "a", "name": "A", "prompt": "p", **task_extra}
    with pytest.raises(ValidationError):
        TaskSuite.model_validate({"name": "s", "tasks": [task]})


@pytest.mark.parametrize(
    "suite_extra",
    [
        {"default_timeout_seconds": 0},
        {"default_timeout_seconds": -1},
        {"default_timeout_seconds": float("nan")},
        {"default_max_retries": -1},
    ],
)
def test_invalid_suite_defaults_are_rejected(suite_extra):
    task = {"id": "a", "name": "A", "prompt": "p"}
    with pytest.raises(ValidationError):
        TaskSuite.model_validate({"name": "s", "tasks": [task], **suite_extra})


def test_zero_retries_and_small_timeouts_are_still_valid():
    task = {"id": "a", "name": "A", "prompt": "p", "max_retries": 0}
    suite = TaskSuite.model_validate(
        {"name": "s", "tasks": [task], "default_timeout_seconds": 0.01}
    )
    assert suite.tasks[0].max_retries == 0
    assert suite.tasks[0].timeout_seconds == 0.01


def test_validate_command_reports_a_negative_timeout(tmp_path):
    from typer.testing import CliRunner

    from agentbench.cli import app

    path = tmp_path / "suite.yaml"
    path.write_text(
        "name: s\ntasks:\n  - {id: a, name: A, prompt: p, timeout_seconds: -5}\n",
        encoding="utf-8",
    )
    result = CliRunner().invoke(app, ["validate", str(path)])
    assert result.exit_code == 1
    assert "timeout_seconds" in result.output


@pytest.mark.parametrize(
    ("name", "data", "expected"),
    [
        ("broken.json", b'{"tasks": [', "invalid JSON"),
        ("broken.yaml", b"tasks: [\n", "invalid YAML"),
        ("latin.yaml", b"name: caf\xe9\n", "not valid UTF-8"),
        ("noext", b"{\n  bad", "invalid YAML"),
    ],
)
def test_load_suite_parse_errors_name_the_file(tmp_path, name, data, expected):
    path = tmp_path / name
    path.write_bytes(data)

    with pytest.raises(SuiteFileError) as exc_info:
        load_suite(path)

    message = str(exc_info.value)
    assert message.startswith(f"{path}: ")
    assert expected in message
    assert exc_info.value.__cause__ is not None


def test_validate_command_prints_the_file_for_a_broken_suite(tmp_path):
    from typer.testing import CliRunner

    from agentbench.cli import app

    path = tmp_path / "broken.json"
    path.write_text("{bad", encoding="utf-8")

    result = CliRunner().invoke(app, ["validate", str(path)])

    assert result.exit_code == 1
    assert "invalid JSON" in result.output
    assert path.name in result.output


def test_describe_validation_error_names_file_and_field_paths(tmp_path, suite_data):
    del suite_data["tasks"][0]["prompt"]
    del suite_data["name"]
    path = tmp_path / "invalid.json"
    path.write_text(json.dumps(suite_data), encoding="utf-8")

    with pytest.raises(ValidationError) as exc_info:
        load_suite(path)
    message = describe_validation_error(path, exc_info.value)

    assert message.startswith(f"{path}: ")
    assert "name: Field required" in message
    assert "tasks[0].prompt: Field required" in message
    assert "\n" not in message
    assert "errors.pydantic.dev" not in message


def test_describe_validation_error_drops_prefix_and_counts_the_rest(tmp_path):
    path = tmp_path / "empty.yaml"
    path.write_text("name: x\ntasks: []\n", encoding="utf-8")
    with pytest.raises(ValidationError) as exc_info:
        load_suite(path)
    assert describe_validation_error(path, exc_info.value) == (
        f"{path}: suite has no tasks"
    )

    path.write_text("tasks: [1, 2, 3, 4]\n", encoding="utf-8")
    with pytest.raises(ValidationError) as exc_info:
        load_suite(path)
    message = describe_validation_error(path, exc_info.value)
    assert message.endswith("(+2 more)")
    assert message.count(";") == 2
