"""Task and Benchmark Suite models."""

from typing import Any

from pydantic import BaseModel, Field, model_validator


class ToolParameter(BaseModel):
    """Specification of a tool input parameter."""

    type: str = "string"
    description: str = ""
    required: bool = False
    default: Any | None = None


class ToolDefinition(BaseModel):
    """Definition of a mock or live tool available to the agent during evaluation."""

    name: str
    description: str
    parameters: dict[str, ToolParameter] = Field(default_factory=dict)
    mock_response: Any | None = None


class EvaluatorConfig(BaseModel):
    """Configuration for a deterministic evaluator."""

    type: str  # e.g., "exact_match", "contains", "regex", "json_schema", "tool_call", "custom"
    expected: Any | None = None
    options: dict[str, Any] = Field(default_factory=dict)
    weight: float = Field(default=1.0, ge=0, allow_inf_nan=False)
    description: str | None = None


class Task(BaseModel):
    """A single benchmark task for an agent to perform."""

    id: str
    name: str
    description: str | None = None
    prompt: str
    system_prompt: str | None = None
    tools: list[ToolDefinition] = Field(default_factory=list)
    evaluators: list[EvaluatorConfig] = Field(default_factory=list)
    expected_output: Any | None = None
    timeout_seconds: float = Field(default=30.0, gt=0, allow_inf_nan=False)
    max_retries: int = Field(default=1, ge=0)
    metadata: dict[str, Any] = Field(default_factory=dict)


class TaskSuite(BaseModel):
    """A collection of tasks that form a benchmark suite."""

    name: str
    version: str = "1.0"
    description: str | None = None
    tasks: list[Task] = Field(default_factory=list)
    default_timeout_seconds: float = Field(default=30.0, gt=0, allow_inf_nan=False)
    default_max_retries: int = Field(default=1, ge=0)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _tasks_are_unique_and_present(self) -> "TaskSuite":
        """Reject an empty suite and task ids that appear more than once."""
        if not self.tasks:
            raise ValueError("suite has no tasks")
        seen: set[str] = set()
        repeated: list[str] = []
        for task in self.tasks:
            if task.id in seen and task.id not in repeated:
                repeated.append(task.id)
            seen.add(task.id)
        if repeated:
            raise ValueError(f"duplicate task ids: {', '.join(map(repr, repeated))}")
        return self

    @model_validator(mode="after")
    def _inherit_suite_defaults(self) -> "TaskSuite":
        """Give tasks that do not set a limit themselves the suite-level default."""
        for task in self.tasks:
            if "timeout_seconds" not in task.model_fields_set:
                task.timeout_seconds = self.default_timeout_seconds
            if "max_retries" not in task.model_fields_set:
                task.max_retries = self.default_max_retries
        return self
