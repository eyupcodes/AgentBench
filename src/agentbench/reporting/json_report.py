"""JSON serialization and deserialization for benchmark reports."""

import json
from pathlib import Path

from pydantic_core import to_json

from agentbench.models.report import BenchmarkReport


def save_report_json(
    report: BenchmarkReport, file_path: str | Path, indent: int = 2
) -> Path:
    """Serialize a BenchmarkReport to a JSON file.

    Values JSON cannot represent (for example an arbitrary object returned by a
    custom agent) are written as their ``repr()`` instead of aborting the save.
    """
    path = Path(file_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.write(to_json(report, indent=indent, fallback=repr))
    return path


def load_report_json(file_path: str | Path) -> BenchmarkReport:
    """Deserialize a BenchmarkReport from a JSON file."""
    path = Path(file_path)
    with open(path, encoding="utf-8-sig") as f:
        data = json.load(f)
    return BenchmarkReport.model_validate(data)
