"""Unit tests for deterministic and tool-call evaluators."""

import pytest

from agentbench.evaluators.base import EvaluationContext
from agentbench.evaluators.custom import CustomEvaluator
from agentbench.evaluators.deterministic import (
    ContainsEvaluator,
    ExactMatchEvaluator,
    JSONSchemaEvaluator,
    NumericToleranceEvaluator,
    RegexEvaluator,
)
from agentbench.evaluators.tool_call import (
    ToolArgumentEvaluator,
    ToolCallCountEvaluator,
    ToolCallSequenceEvaluator,
)
from agentbench.models.event import ToolCallEvent
from agentbench.models.result import EvaluationResult
from agentbench.models.task import EvaluatorConfig, Task


def _make_context(output, tool_calls=None, expected=None):
    task = Task(id="test", name="Test", prompt="prompt", expected_output=expected)
    return EvaluationContext(
        task=task,
        output=output,
        tool_calls=tool_calls or [],
    )


def test_exact_match_evaluator():
    evaluator = ExactMatchEvaluator(
        EvaluatorConfig(type="exact_match", expected="hello world")
    )

    # Success
    res1 = evaluator.evaluate(_make_context("hello world"))
    assert res1.passed is True
    assert res1.score == 1.0

    # Whitespace strip
    res2 = evaluator.evaluate(_make_context("  hello world \n"))
    assert res2.passed is True

    # Failure
    res3 = evaluator.evaluate(_make_context("different"))
    assert res3.passed is False
    assert res3.score == 0.0


def test_contains_evaluator():
    evaluator = ContainsEvaluator(
        EvaluatorConfig(type="contains", expected=["Paris", "France"])
    )

    res1 = evaluator.evaluate(_make_context("The capital of France is Paris."))
    assert res1.passed is True

    res2 = evaluator.evaluate(_make_context("The capital of Spain is Madrid."))
    assert res2.passed is False
    assert res2.score == 0.0

    # Partial match
    res3 = evaluator.evaluate(_make_context("France is in Europe."))
    assert res3.passed is False
    assert res3.score == 0.5


def test_regex_evaluator():
    evaluator = RegexEvaluator(
        EvaluatorConfig(type="regex", options={"pattern": r"\b\d{3}-\d{4}\b"})
    )
    res1 = evaluator.evaluate(_make_context("Phone: 555-1234"))
    assert res1.passed is True

    res2 = evaluator.evaluate(_make_context("No phone here"))
    assert res2.passed is False


def test_json_schema_evaluator():
    evaluator = JSONSchemaEvaluator(
        EvaluatorConfig(
            type="json_schema",
            expected={"name": "Alice", "age": 30},
            options={"required_keys": ["name", "age"]},
        )
    )

    res1 = evaluator.evaluate(
        _make_context('{"name": "Alice", "age": 30, "extra": true}')
    )
    assert res1.passed is True

    res2 = evaluator.evaluate(_make_context('{"name": "Alice", "age": 35}'))
    assert res2.passed is False
    assert "Value mismatches" in res2.reason

    res3 = evaluator.evaluate(_make_context("invalid json"))
    assert res3.passed is False


def test_json_schema_falls_back_to_task_expected_output():
    evaluator = JSONSchemaEvaluator(EvaluatorConfig(type="json_schema"))
    expected = {"status": "ok"}

    assert evaluator.evaluate(
        _make_context('{"status": "ok"}', expected=expected)
    ).passed
    wrong = evaluator.evaluate(_make_context('{"status": "bad"}', expected=expected))
    assert wrong.passed is False
    assert "Value mismatches" in wrong.reason
    missing = evaluator.evaluate(_make_context('{"other": 1}', expected=expected))
    assert missing.passed is False
    assert "Missing required keys" in missing.reason


def test_json_schema_evaluator_config_expected_wins_over_task():
    evaluator = JSONSchemaEvaluator(
        EvaluatorConfig(type="json_schema", expected={"a": 1})
    )
    result = evaluator.evaluate(_make_context('{"a": 1}', expected={"a": 2}))
    assert result.passed is True


def test_json_schema_string_required_keys_is_one_key():
    evaluator = JSONSchemaEvaluator(
        EvaluatorConfig(type="json_schema", options={"required_keys": "name"})
    )
    assert evaluator.evaluate(_make_context('{"name": "x"}')).passed is True
    result = evaluator.evaluate(_make_context('{"n": 1, "a": 1, "m": 1, "e": 1}'))
    assert result.passed is False
    assert "['name']" in result.reason


def test_json_schema_invalid_required_keys_fails_clearly():
    evaluator = JSONSchemaEvaluator(
        EvaluatorConfig(type="json_schema", options={"required_keys": 5})
    )
    result = evaluator.evaluate(_make_context('{"a": 1}'))
    assert result.passed is False
    assert "required_keys" in result.reason


def test_regex_evaluator_case_insensitive_and_dotall():
    config = EvaluatorConfig(
        type="regex",
        expected="^hello.*world$",
        options={"case_sensitive": False, "dotall": True},
    )
    evaluator = RegexEvaluator(config)
    assert evaluator.evaluate(_make_context("HELLO\nbig\nWORLD")).passed is True
    strict = RegexEvaluator(EvaluatorConfig(type="regex", expected="^hello.*world$"))
    assert strict.evaluate(_make_context("HELLO\nbig\nWORLD")).passed is False


def test_numeric_tolerance_evaluator():
    evaluator = NumericToleranceEvaluator(
        EvaluatorConfig(
            type="numeric_tolerance", expected=3.14159, options={"tolerance": 0.001}
        )
    )
    assert evaluator.evaluate(_make_context(3.1419)).passed is True
    assert evaluator.evaluate(_make_context(3.1500)).passed is False


def test_numeric_tolerance_without_expected_value_fails_clearly():
    evaluator = NumericToleranceEvaluator(EvaluatorConfig(type="numeric_tolerance"))
    result = evaluator.evaluate(_make_context(3.14))
    assert result.passed is False
    assert result.score == 0.0
    assert "No expected value" in result.reason


def test_tool_call_evaluators():
    tools = [
        ToolCallEvent(tool_name="search", tool_input={"query": "weather"}),
        ToolCallEvent(tool_name="calculator", tool_input={"expr": "10+5"}),
    ]

    # Count evaluator
    cnt_eval = ToolCallCountEvaluator(
        EvaluatorConfig(type="tool_call_count", options={"exact_calls": 2})
    )
    assert cnt_eval.evaluate(_make_context("done", tool_calls=tools)).passed is True

    # Sequence evaluator
    seq_eval = ToolCallSequenceEvaluator(
        EvaluatorConfig(
            type="tool_call_sequence", options={"sequence": ["search", "calculator"]}
        )
    )
    assert seq_eval.evaluate(_make_context("done", tool_calls=tools)).passed is True

    # Argument evaluator
    arg_eval = ToolArgumentEvaluator(
        EvaluatorConfig(
            type="tool_argument",
            options={"tool_name": "search", "expected_args": {"query": "weather"}},
        )
    )
    assert arg_eval.evaluate(_make_context("done", tool_calls=tools)).passed is True


def test_custom_evaluator():
    def my_eval_fn(ctx):
        return len(str(ctx.output)) > 5

    custom_eval = CustomEvaluator(fn=my_eval_fn)
    assert custom_eval.evaluate(_make_context("123456")).passed is True
    assert custom_eval.evaluate(_make_context("123")).passed is False


@pytest.mark.parametrize(
    ("returned_score", "passed", "score"),
    [
        (-1, False, 0.0),
        (0, False, 0.0),
        (0.75, False, 0.75),
        (1, True, 1.0),
        (2.5, True, 1.0),
    ],
)
def test_custom_evaluator_clamps_scores_without_passing_partial_credit(
    returned_score, passed, score
):
    evaluator = CustomEvaluator(fn=lambda ctx: returned_score)

    result = evaluator.evaluate(_make_context("answer"))

    assert result.passed is passed
    assert result.score == score
    assert result.actual == "answer"


def test_custom_evaluator_preserves_structured_verdict():
    def evaluate_answer(ctx):
        return EvaluationResult(
            evaluator_type="domain_check",
            passed=False,
            score=0.25,
            expected="complete answer",
            actual=ctx.output,
            reason="Missing supporting evidence",
            metadata={"missing_fields": ["evidence"]},
        )

    result = CustomEvaluator(fn=evaluate_answer).evaluate(_make_context("answer"))

    assert result.model_dump() == {
        "evaluator_type": "domain_check",
        "passed": False,
        "score": 0.25,
        "expected": "complete answer",
        "actual": "answer",
        "reason": "Missing supporting evidence",
        "metadata": {"missing_fields": ["evidence"]},
    }


def test_custom_evaluator_converts_handler_exception_to_failed_result():
    def broken_evaluator(ctx):
        raise ValueError("Invalid answer format")

    result = CustomEvaluator(fn=broken_evaluator).evaluate(_make_context("answer"))

    assert result.evaluator_type == "custom"
    assert result.passed is False
    assert result.score == 0.0
    assert "Invalid answer format" in result.reason


def _custom_from_path(path):
    return CustomEvaluator(EvaluatorConfig(type="custom", options={"function": path}))


def test_custom_evaluator_import_path_resolves():
    result = _custom_from_path("builtins.bool").evaluate(_make_context("x"))
    assert result.passed is True


def test_custom_evaluator_missing_module_fails_cleanly():
    result = _custom_from_path("no_such_module_xyz.check").evaluate(_make_context("x"))
    assert result.passed is False
    assert result.score == 0.0
    assert "no_such_module_xyz.check" in result.reason


def test_custom_evaluator_missing_attribute_fails_cleanly():
    result = _custom_from_path("os.path.no_such_function").evaluate(_make_context("x"))
    assert result.passed is False
    assert "Cannot load custom function 'os.path.no_such_function'" in result.reason


def test_custom_evaluator_non_callable_target_fails_cleanly():
    result = _custom_from_path("os.sep").evaluate(_make_context("x"))
    assert result.passed is False
    assert "not callable" in result.reason


_TOOLS = [
    ToolCallEvent(tool_name="search", tool_input={"query": "weather"}),
    ToolCallEvent(tool_name="calculator", tool_input={"expr": "10+5"}),
]


def test_tool_call_count_reports_each_violated_bound():
    config = EvaluatorConfig(
        type="tool_call_count", options={"min_calls": 3, "max_calls": 1}
    )
    res = ToolCallCountEvaluator(config).evaluate(
        _make_context("done", tool_calls=_TOOLS)
    )
    assert res.passed is False
    assert res.score == 0.0
    assert "at least 3" in res.reason
    assert "at most 1" in res.reason


def test_tool_call_count_filters_by_tool_name():
    config = EvaluatorConfig(
        type="tool_call_count", options={"tool_name": "search", "exact_calls": 2}
    )
    res = ToolCallCountEvaluator(config).evaluate(
        _make_context("done", tool_calls=_TOOLS)
    )
    assert res.passed is False
    assert res.actual == {"count": 1, "target": "tool 'search'"}
    assert "exactly 2" in res.reason


def test_tool_call_sequence_out_of_order_fails():
    config = EvaluatorConfig(
        type="tool_call_sequence", options={"sequence": ["calculator", "search"]}
    )
    res = ToolCallSequenceEvaluator(config).evaluate(
        _make_context("done", tool_calls=_TOOLS)
    )
    assert res.passed is False
    assert res.actual == ["search", "calculator"]


def test_tool_call_sequence_strict_requires_exact_match():
    config = EvaluatorConfig(
        type="tool_call_sequence", options={"sequence": ["search"], "strict": True}
    )
    res = ToolCallSequenceEvaluator(config).evaluate(
        _make_context("done", tool_calls=_TOOLS)
    )
    assert res.passed is False
    assert "Expected sequence" in res.reason


def test_tool_argument_mismatch_lists_actual_inputs():
    config = EvaluatorConfig(
        type="tool_argument",
        options={"tool_name": "search", "expected_args": {"query": "news"}},
    )
    res = ToolArgumentEvaluator(config).evaluate(
        _make_context("done", tool_calls=_TOOLS)
    )
    assert res.passed is False
    assert res.actual == [{"query": "weather"}]


def test_tool_argument_without_tool_name_matches_any_call():
    config = EvaluatorConfig(
        type="tool_argument", options={"expected_args": {"expr": "10+5"}}
    )
    res = ToolArgumentEvaluator(config).evaluate(
        _make_context("done", tool_calls=_TOOLS)
    )
    assert res.passed is True


def test_tool_call_count_without_bounds_fails():
    config = EvaluatorConfig(type="tool_call_count", options={"tool_name": "search"})
    res = ToolCallCountEvaluator(config).evaluate(
        _make_context("done", tool_calls=_TOOLS)
    )
    assert res.passed is False
    assert "min_calls" in res.reason


def test_tool_call_sequence_without_sequence_fails():
    config = EvaluatorConfig(type="tool_call_sequence")
    res = ToolCallSequenceEvaluator(config).evaluate(
        _make_context("done", tool_calls=_TOOLS)
    )
    assert res.passed is False
    assert "sequence" in res.reason


def test_tool_argument_with_no_calls_does_not_name_none():
    config = EvaluatorConfig(
        type="tool_argument", options={"expected_args": {"query": "x"}}
    )
    res = ToolArgumentEvaluator(config).evaluate(_make_context("done"))
    assert res.passed is False
    assert "None" not in res.reason
    assert "No tool calls" in res.reason


@pytest.mark.parametrize(
    "options", [{}, {"expected_args": {}}, {"expected_args": None}]
)
def test_tool_argument_fails_without_expected_args(options):
    config = EvaluatorConfig(
        type="tool_argument", options={"tool_name": "search", **options}
    )
    res = ToolArgumentEvaluator(config).evaluate(
        _make_context("done", tool_calls=_TOOLS)
    )
    assert res.passed is False
    assert res.score == 0.0
    assert "expected_args" in res.reason


def test_tool_argument_fails_when_expected_args_is_not_a_mapping():
    config = EvaluatorConfig(
        type="tool_argument",
        options={"tool_name": "search", "expected_args": ["query"]},
    )
    res = ToolArgumentEvaluator(config).evaluate(
        _make_context("done", tool_calls=_TOOLS)
    )
    assert res.passed is False
    assert "expected_args" in res.reason


@pytest.mark.parametrize("expected", [None, [], "", [""], [None]])
def test_contains_fails_without_expected_substrings(expected):
    evaluator = ContainsEvaluator(EvaluatorConfig(type="contains", expected=expected))

    result = evaluator.evaluate(_make_context("None of it, but some output"))

    assert result.passed is False
    assert result.score == 0.0
    assert "No expected substrings" in result.reason


def test_contains_uses_task_expected_output_when_config_is_empty():
    evaluator = ContainsEvaluator(EvaluatorConfig(type="contains"))

    result = evaluator.evaluate(_make_context("the answer is 42", expected="42"))

    assert result.passed is True


@pytest.mark.parametrize("options", [{}, {"pattern": ""}])
def test_regex_fails_without_pattern(options):
    evaluator = RegexEvaluator(EvaluatorConfig(type="regex", options=options))

    result = evaluator.evaluate(_make_context("any output at all"))

    assert result.passed is False
    assert result.score == 0.0
    assert "No pattern specified" in result.reason


@pytest.mark.parametrize("output", [0, 0.0, False])
def test_contains_matches_falsy_outputs(output):
    evaluator = ContainsEvaluator(
        EvaluatorConfig(type="contains", expected=str(output))
    )

    assert evaluator.evaluate(_make_context(output)).passed is True


def test_regex_matches_falsy_output():
    evaluator = RegexEvaluator(
        EvaluatorConfig(type="regex", options={"pattern": "^False$"})
    )

    assert evaluator.evaluate(_make_context(False)).passed is True


def test_regex_accepts_falsy_expected_as_pattern():
    evaluator = RegexEvaluator(EvaluatorConfig(type="regex", expected=0))

    result = evaluator.evaluate(_make_context("0"))

    assert result.passed is True
    assert "No pattern specified" not in result.reason


def test_contains_with_none_output_still_fails():
    evaluator = ContainsEvaluator(EvaluatorConfig(type="contains", expected="x"))

    assert evaluator.evaluate(_make_context(None)).passed is False


def test_exact_match_treats_composed_and_decomposed_accents_as_equal():
    evaluator = ExactMatchEvaluator(
        EvaluatorConfig(type="exact_match", expected="café")
    )

    assert evaluator.evaluate(_make_context("café")).passed is True
    assert evaluator.evaluate(_make_context("cafe")).passed is False


def test_exact_match_case_insensitive_uses_casefold():
    evaluator = ExactMatchEvaluator(
        EvaluatorConfig(
            type="exact_match", expected="STRASSE", options={"case_sensitive": False}
        )
    )

    assert evaluator.evaluate(_make_context("straße")).passed is True


def test_case_insensitive_evaluators_fold_the_turkish_dotted_capital_i():
    exact = ExactMatchEvaluator(
        EvaluatorConfig(
            type="exact_match", expected="istanbul", options={"case_sensitive": False}
        )
    )
    contains = ContainsEvaluator(
        EvaluatorConfig(
            type="contains", expected="İSTANBUL", options={"case_sensitive": False}
        )
    )

    assert exact.evaluate(_make_context("İstanbul")).passed is True
    assert contains.evaluate(_make_context("a trip to istanbul")).passed is True


def test_case_insensitive_evaluators_fold_the_turkish_dotless_i():
    exact = ExactMatchEvaluator(
        EvaluatorConfig(
            type="exact_match", expected="ısparta", options={"case_sensitive": False}
        )
    )
    contains = ContainsEvaluator(
        EvaluatorConfig(
            type="contains", expected="ISPARTA", options={"case_sensitive": False}
        )
    )

    assert exact.evaluate(_make_context("ISPARTA")).passed is True
    assert contains.evaluate(_make_context("a trip to ısparta")).passed is True


def test_case_sensitive_exact_match_still_tells_dotted_capital_i_apart():
    evaluator = ExactMatchEvaluator(
        EvaluatorConfig(type="exact_match", expected="istanbul")
    )

    assert evaluator.evaluate(_make_context("İstanbul")).passed is False
    assert evaluator.evaluate(_make_context("ıstanbul")).passed is False


def test_contains_matches_decomposed_accents_and_casefolded_text():
    evaluator = ContainsEvaluator(
        EvaluatorConfig(type="contains", expected=["café", "STRASSE"])
    )

    result = evaluator.evaluate(_make_context("Ein café an der Straße"))

    assert result.passed is True
    assert result.score == 1.0


def test_contains_case_sensitive_still_distinguishes_case_but_not_composition():
    config = {"case_sensitive": True}
    evaluator = ContainsEvaluator(
        EvaluatorConfig(type="contains", expected="Café", options=config)
    )

    assert evaluator.evaluate(_make_context("Café open")).passed is True
    assert evaluator.evaluate(_make_context("café open")).passed is False


def _numeric(expected, output, **options):
    evaluator = NumericToleranceEvaluator(
        EvaluatorConfig(type="numeric_tolerance", expected=expected, options=options)
    )
    return evaluator.evaluate(_make_context(output))


def test_numeric_tolerance_matches_equal_infinities():
    assert _numeric("inf", "inf").passed is True
    assert _numeric("-inf", float("-inf")).passed is True
    assert _numeric("inf", "-inf").passed is False


def test_numeric_tolerance_nan_never_matches():
    assert _numeric("nan", "nan").passed is False


@pytest.mark.parametrize("tolerance", [-1, float("nan"), "abc", None, True])
def test_numeric_tolerance_rejects_invalid_tolerance(tolerance):
    result = _numeric(1, 1.0, tolerance=tolerance)

    assert result.passed is False
    assert "Invalid tolerance" in result.reason


def test_numeric_tolerance_rejects_boolean_values():
    assert "Boolean" in _numeric(1, True).reason
    assert _numeric(True, 1).passed is False


@pytest.mark.parametrize(
    ("path", "error", "message"),
    [
        (
            "agentbench_no_such_module.Check",
            ValueError,
            "Cannot import 'agentbench_no_such_module.Check'",
        ),
        ("os.NoSuchCheck", ValueError, "module 'os' has no attribute 'NoSuchCheck'"),
        (
            "os.path.join",
            TypeError,
            "'os.path.join' must be a class inheriting from BaseEvaluator",
        ),
        (
            "json.JSONDecoder",
            TypeError,
            "'json.JSONDecoder' must be a class inheriting from BaseEvaluator",
        ),
    ],
)
def test_get_evaluator_reports_invalid_dotted_paths(
    path: str, error: type[Exception], message: str
) -> None:
    from agentbench.evaluators.registry import get_evaluator

    with pytest.raises(error, match=message):
        get_evaluator(EvaluatorConfig(type=path))


def test_get_evaluator_accepts_dotted_path_to_subclass() -> None:
    from agentbench.evaluators.registry import get_evaluator

    evaluator = get_evaluator(
        EvaluatorConfig(
            type="agentbench.evaluators.deterministic.ContainsEvaluator", expected="x"
        )
    )
    assert type(evaluator).__name__ == "ContainsEvaluator"


def test_custom_evaluator_empty_module_name_fails_cleanly():
    result = _custom_from_path(".check").evaluate(_make_context("x"))
    assert result.passed is False
    assert result.score == 0.0
    assert "Cannot load custom function '.check'" in result.reason


def test_custom_evaluator_module_failing_on_import_fails_cleanly(tmp_path, monkeypatch):
    (tmp_path / "broken_eval_module.py").write_text("raise NameError('boom')\n")
    monkeypatch.syspath_prepend(str(tmp_path))

    result = _custom_from_path("broken_eval_module.check").evaluate(_make_context("x"))

    assert result.passed is False
    assert "Cannot load custom function 'broken_eval_module.check'" in result.reason
    assert "boom" in result.reason


@pytest.mark.parametrize("value", [123, None, "check", ["a.b"]])
def test_custom_evaluator_rejects_malformed_function_option(value):
    result = _custom_from_path(value).evaluate(_make_context("x"))

    assert result.passed is False
    assert result.score == 0.0
    assert "must be a dotted path" in result.reason
    assert repr(value) in result.reason


@pytest.mark.parametrize(
    ("output", "expected", "passed"),
    [
        (True, 1, False),
        (1, True, False),
        (False, 0, False),
        ([1, 0], [True, False], False),
        ({"a": [True]}, {"a": [1]}, False),
        (True, True, True),
        (1, 1.0, True),
        ([1, {"a": False}], [1.0, {"a": False}], True),
    ],
)
def test_exact_match_does_not_equal_a_boolean_to_a_number(output, expected, passed):
    evaluator = ExactMatchEvaluator(
        EvaluatorConfig(type="exact_match", expected=expected)
    )

    assert evaluator.evaluate(_make_context(output)).passed is passed


@pytest.mark.parametrize(
    ("output", "expected", "passed"),
    [
        ('{"ok": true}', {"ok": 1}, False),
        ('{"n": 1}', {"n": True}, False),
        ('{"n": 0}', {"n": False}, False),
        ('{"ok": true}', {"ok": True}, True),
        ('{"n": 1.0}', {"n": 1}, True),
    ],
)
def test_json_schema_does_not_equal_a_boolean_to_a_number(output, expected, passed):
    evaluator = JSONSchemaEvaluator(
        EvaluatorConfig(type="json_schema", expected=expected)
    )

    result = evaluator.evaluate(_make_context(output))

    assert result.passed is passed
    if not passed:
        assert "Value mismatches" in result.reason


def _tool_argument_passes(expected_args, tool_input):
    config = EvaluatorConfig(
        type="tool_argument",
        options={"tool_name": "search", "expected_args": expected_args},
    )
    calls = [ToolCallEvent(tool_name="search", tool_input=tool_input)]
    return ToolArgumentEvaluator(config).evaluate(
        _make_context("done", tool_calls=calls)
    )


@pytest.mark.parametrize(
    ("expected_args", "tool_input"),
    [
        ({"flag": True}, {"flag": 1}),
        ({"n": 1}, {"n": True}),
        ({"n": 0}, {"n": False}),
        ({"items": [True]}, {"items": [1]}),
        ({"opts": {"x": True}}, {"opts": {"x": 1}}),
    ],
)
def test_tool_argument_does_not_equate_booleans_and_numbers(expected_args, tool_input):
    assert _tool_argument_passes(expected_args, tool_input).passed is False


@pytest.mark.parametrize(
    ("expected_args", "tool_input"),
    [
        ({"flag": True}, {"flag": True}),
        ({"n": 1}, {"n": 1.0}),
        ({"opts": {"x": [1, False]}}, {"opts": {"x": [1.0, False]}, "extra": 1}),
    ],
)
def test_tool_argument_still_matches_equal_values(expected_args, tool_input):
    assert _tool_argument_passes(expected_args, tool_input).passed is True
