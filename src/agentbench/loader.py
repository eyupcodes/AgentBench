"""Suite loaders and validation for YAML and JSON files."""

import json
from pathlib import Path

import yaml
from pydantic import ValidationError

from agentbench.models.task import TaskSuite


class SuiteFileError(ValueError):
    """A suite file could not be decoded or parsed; the message names the file."""


def _parse(path: Path, content: str) -> object:
    suffix = path.suffix.lower()
    try:
        if suffix in [".yaml", ".yml"]:
            return yaml.safe_load(content)
        if suffix == ".json":
            return json.loads(content)
        # Parse JSON first to preserve its Unicode escape semantics.
        try:
            return json.loads(content)
        except json.JSONDecodeError:
            return yaml.safe_load(content)
    except json.JSONDecodeError as exc:
        raise SuiteFileError(
            f"{path}: invalid JSON ({exc.msg} at line {exc.lineno}, column {exc.colno})"
        ) from exc
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f" at line {mark.line + 1}, column {mark.column + 1}" if mark else ""
        problem = getattr(exc, "problem", None) or "invalid syntax"
        raise SuiteFileError(f"{path}: invalid YAML ({problem}{where})") from exc


def describe_validation_error(
    path: str | Path, error: ValidationError, shown: int = 3
) -> str:
    """One line for a schema error: the file, then the first few field problems.

    ``tasks[0].prompt: Field required; name: Field required (+2 more)``. Pydantic's
    ``Value error, `` prefix on custom validator messages is dropped.
    """
    problems = []
    for item in error.errors()[:shown]:
        where = "".join(
            f"[{part}]" if isinstance(part, int) else f".{part}" for part in item["loc"]
        ).lstrip(".")
        message = item["msg"].removeprefix("Value error, ")
        problems.append(f"{where}: {message}" if where else message)
    hidden = error.error_count() - shown
    return (
        f"{path}: " + "; ".join(problems) + (f" (+{hidden} more)" if hidden > 0 else "")
    )


def load_suite(file_path: str | Path) -> TaskSuite:
    """Load and validate a TaskSuite from a YAML or JSON file."""
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"Suite file not found: {file_path}")

    # utf-8-sig drops the BOM that Excel and Windows editors prepend.
    try:
        with open(path, encoding="utf-8-sig") as f:
            content = f.read()
    except UnicodeDecodeError as exc:
        raise SuiteFileError(f"{path}: not valid UTF-8 text ({exc.reason})") from exc

    raw_data = _parse(path, content)

    if not isinstance(raw_data, dict):
        raise ValueError(
            f"Invalid suite file format in {file_path}. Root must be a dictionary."
        )

    return TaskSuite.model_validate(raw_data)


def save_suite(suite: TaskSuite, file_path: str | Path) -> Path:
    """Save a TaskSuite to YAML or JSON based on file extension."""
    path = Path(file_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    data = suite.model_dump(exclude_none=True)

    if path.suffix.lower() in [".yaml", ".yml"]:
        with open(path, "w", encoding="utf-8") as f:
            yaml.safe_dump(data, f, sort_keys=False, allow_unicode=True)
    else:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)

    return path
