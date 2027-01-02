# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- `python -m agentbench` runs the CLI, like the `agentbench` script, for environments where the script is not on `PATH` (#113).

### Fixed

- The `tool_argument` evaluator no longer treats a JSON boolean as a number when comparing tool arguments (`true` against an expected `1`, or `1` against `true`, also inside lists and objects, now fails); `1` and `1.0` still match, as before (#115).
- Case-insensitive evaluators (`exact_match` and `contains` with `case_sensitive: false`) fold the Turkish dotless `ı` to `i`, so `ısparta` matches `ISPARTA`; words that differ only in `ı` versus `i` are no longer told apart there, while the default case-sensitive comparison still distinguishes them (#111).
- `agentbench compare` and `compare_reports` fail when a task that passed in the baseline is missing from the candidate, and warn naming it; before, a candidate that crashed early or dropped tasks could pass (even with a higher pass rate). `--allow-missing-tasks` / `allow_missing_tasks=True` restores the old behaviour for intentional suite changes (#109).
- `agentbench validate` now builds every task's evaluators and compiles regex patterns, so an unknown evaluator type or an invalid regular expression is reported as `task <id>: ...` with exit 1 instead of `Suite is valid!` followed by failing tasks at run time (#107).
- `exact_match` and `json_schema` no longer treat a JSON boolean as a number (`true` against an expected `1`, or `1` against `true`, also inside lists and objects, now fails); `1` and `1.0` still match, as before (#103).
- The Markdown report writes a task id containing backticks with a fence longer than any backtick run in it (padded when it starts or ends with one) and only turns line breaks into spaces, so ids such as ``a``**b** render literally and ids that differ only in spacing stay distinct (#99).
- The Markdown report (`agentbench run --export-md`, `agentbench report --md`) escapes `|` and turns line breaks into spaces in task ids, names and failure reasons, so a task named `A | B`, a regex reason or a multi-line agent error no longer adds columns or splits the table row (#97).
- `agentbench validate` and `agentbench run` report a suite that fails schema validation as one line that names the file and the first few field problems (`suite.yaml: name: Field required; tasks[0].prompt: Field required (+1 more)`) instead of pydantic's multi-line report; `load_suite` still raises `ValidationError` (#95).
- `agentbench run --output` and `save_report_json` write an agent output or tool payload that is not JSON-serializable (for example an arbitrary object) as its `repr()` instead of failing with a `PydanticSerializationError` traceback after the run and losing the report (#93).
- `agentbench init` reports a `--dir` that is a file, an unwritable directory or suite file, and a directory named `sample_suite.yaml` as a one-line `Failed to initialize sample suite:` error (exit 1) instead of a traceback or a silent skip (#91).
- The `GenericLLMAgent` HTTP adapter sends its request from a worker thread instead of blocking the event loop, so `--concurrency` now overlaps HTTP requests and the task timeout can cancel a slow endpoint (#89).
- `load_suite`, `agentbench validate` and `agentbench run` name the suite file when it is invalid JSON, invalid YAML or not UTF-8 (`<path>: invalid JSON (... at line 1, column 2)`) instead of printing a bare parser or codec message; the new `SuiteFileError` is a `ValueError`, so it replaces `json.JSONDecodeError`/`yaml.YAMLError`/`UnicodeDecodeError` for such files (#87).
- `agentbench validate` and `load_suite` reject `timeout_seconds`/`default_timeout_seconds` that are zero, negative or not finite, negative `max_retries`/`default_max_retries`, and evaluator weights that are infinite or NaN; before, they passed validation and `run` could print `Avg Score: nan%` (#85).
- The `custom` evaluator reports a failed result, naming the path, when its function cannot be loaded for any reason (empty module name, error while importing the module) instead of aborting the run, and a non-string or dotless `function` option now says what was expected (#83).
- Invalid dotted paths for `--agent` and custom evaluator types report the full path and the cause (module not importable, no such class, not a subclass of `BaseAgent`/`BaseEvaluator`) instead of a bare `No module named ...` or `issubclass() arg 1 must be a class` (#77).

### Added

- `agentbench run --export-html PATH` and `agentbench report REPORT.json --export-html PATH` write a self-contained HTML report (inline CSS, no scripts) with the summary, a task table and a collapsible trace per task (evaluations, tool calls, events); all values are escaped and the path cannot overwrite the suite or another report; also `generate_html_report` in `agentbench.reporting` (#105).
- `agentbench compare BASELINE CANDIDATE` (and `compare_reports`) compares two JSON reports, lists newly failing, newly passing and unmatched tasks, and exits 1 when the pass rate drops by more than `--max-pass-rate-drop` points (default 0) or, with `--max-score-drop`, the average score does; `--export-md` writes a Markdown summary (#101).
- `agentbench --version` prints the installed version, like the `version` subcommand (#81).
- The package ships a PEP 561 `py.typed` marker (included in the wheel), so type checkers use its annotations in downstream projects (#73).

### Fixed

- `exact_match` and `contains` with `case_sensitive: false` treat the Turkish dotted capital `İ` as `i`, so `İstanbul` matches `istanbul`; case-sensitive matching is unchanged (#75).
- `TaskSuite` rejects a suite with no tasks and task ids that appear more than once, so `agentbench validate` exits 1 and `agentbench run` no longer reports a vacuous `0/0` pass with exit 0 for an empty suite (#71).

### Changed

- CI also runs on Python 3.13, and the package declares it in its classifiers (#69).
- Dependabot proposes monthly, grouped updates for GitHub Actions and pip dependencies; CI uses a read-only `contents` token and cancels superseded runs of the same ref (#60).
- `mypy` runs in strict mode, and CI fails when branch coverage drops below 90% (the gate was 80% on line coverage) (#58).

### Fixed
- `agentbench run` exits 1 before running any task when `--output` or `--export-md` is the same file as `--suite` or as the other report, instead of overwriting it (#67).
- `GenericLLMAgent` keeps the HTTP status in its error when the server's error body is not UTF-8 (previously a `UnicodeDecodeError` hid it) and truncates the body to 2000 bytes instead of copying a whole HTML page into the report (#65).
- The `json_schema` evaluator falls back to the task's `expected_output` when it has no `expected` (previously any JSON object passed), treats a string `required_keys` as one key instead of its characters, and fails with a clear reason for other non-list values (#56).
- `GenericLLMAgent` counts tokens only from non-negative integers (string counts were concatenated, so `"5"` + `"3"` gave 53), joins typed `content` parts into text, raises a clear error for a reply that carries an `error` instead of choices or has wrongly typed `choices`, `message` or `tool_calls`, skips malformed tool-call entries, and accepts tool `arguments` that are already an object (#54).
- The `numeric_tolerance` evaluator passes equal infinities, and fails with a clear reason for a negative, NaN or non-numeric `tolerance` and for boolean values instead of crashing or accepting `True` as `1` (#51).
- `contains` and `regex` evaluators no longer treat falsy outputs (`0`, `0.0`, `False`) or an `expected: 0` pattern as empty text; only `None` means no output (#48).
- `exact_match` compares strings after NFC normalization and `contains` after NFKC normalization, and case-insensitive modes use `casefold()`; composed and decomposed accents (`café`) and `ß`/`SS` no longer count as different (#50).

### Changed
- A task's `overall_score` is now the weighted mean of its evaluator scores, using each evaluator's `weight` (default 1.0, so existing suites score the same); negative weights are rejected (#41).

### Added
- `agentbench run --min-pass-rate PERCENT` exits 1 only when the suite pass rate is below the threshold, so CI can gate non-deterministic agents on a pass rate instead of on every task passing (#44).
- `agentbench run --fail-fast` stops starting new tasks after the first failed task; `stop_on_first_failure` is now also honoured with `--concurrency` above 1 (#32).

### Fixed
- `agentbench run` checks `--output` and `--export-md` before starting the suite, so an unwritable path no longer discards the results of a finished run (#46).
- `agentbench run` now exits with code 1 when any task times out or errors, not only when an evaluation fails (#40).
- The `numeric_tolerance` evaluator fails with a clear reason when no expected value is configured, and an empty `OPENAI_BASE_URL` falls back to the default endpoint (#38).
- Suite-level `default_timeout_seconds` and `default_max_retries` now apply to tasks that do not set `timeout_seconds` / `max_retries` themselves; they were previously ignored (#36).
- Task ids, names, error text and event messages containing square brackets (such as `[/x]`) no longer crash or get mangled in the `run` results table, `--verbose` event log, `report --md` and CLI error lines; `--verbose` shows the event type again (#34).
- The `tool_argument` evaluator fails with a clear reason when `expected_args` is missing, empty or not a mapping, instead of passing any call to the tool (#27).
- `contains` and `regex` evaluators now fail with a clear reason when no expected substrings or pattern are configured, instead of passing every output (`contains` also no longer searched for the text "none") (#25).
- `GenericLLMAgent` raises a clear error when the endpoint replies with JSON that is not an object, and its outgoing request (system prompt, tool spec, auth) is now covered by tests (#29).
- Suite files and report JSON with a UTF-8 BOM (Excel, Windows editors) now load instead of failing to parse (#23).

### Added
- Custom evaluator regression tests cover partial credit, score clamping, structured verdict preservation, and handler exceptions reported as failed evaluations.
- Report regression tests cover mixed success, failure, timeout, and error metrics, resource totals, and JSON round trips for mixed and empty suites.
- Regression tests for `ScriptedAgent` cover awaited handlers with tool/token accounting, JSON parsing and malformed-input fallback, and preservation of falsy expected outputs.

### Fixed
- `GenericLLMAgent` no longer crashes on `null` `usage`, token counts, `message` or `tool_calls` in a reply, and keeps tool arguments that are not a JSON object under `raw` (#21).
- JSON suites with missing or unrecognized extensions now preserve escaped Unicode characters outside the BMP (such as emoji); regression tests also cover YAML/JSON round trips and invalid input validation.
- `tool_call_count` without `min_calls`/`max_calls`/`exact_calls` and `tool_call_sequence` without a `sequence` now fail with a reason naming the missing option instead of passing for any trace; `tool_argument` no longer reports tool `'None'` when no tool was called (#15).
- `agentbench run` rejects `--concurrency` below 1, non-positive `--timeout` and negative `--retries` as usage errors, and reports an unwritable `--output` or `--export-md` path with a one-line error and exit code 1 instead of a traceback (#13).
- A custom evaluator whose `function` path cannot be imported now yields a failed result naming the path, instead of raising (#10).
- `BenchmarkRunner` records a failed evaluation when an evaluator cannot be built or raises, so one bad task no longer aborts the whole suite (#10).

## [0.1.1] - 2026-10-17

### Added
- `ruff format --check` and `ruff check` steps in CI, with the existing findings fixed (#5).

### Fixed
- `pytest-cov` is now part of the `dev` extra so `pytest --cov=agentbench` works as documented; CI enforces an 80% coverage gate (#3).

## [0.1.0] - 2026-08-31

### Added
- Core Agent Adapter interface (`BaseAgent`, `AgentExecutionContext`, `AgentResponse`).
- Built-in adapters: `MockAgent`, `ScriptedAgent`, and `GenericLLMAgent` (OpenAI-compatible HTTP client).
- Dynamic adapter registry (`get_adapter`, `register_adapter`, `list_adapters`).
- Deterministic evaluators:
  - `ExactMatchEvaluator`
  - `ContainsEvaluator`
  - `RegexEvaluator`
  - `JSONSchemaEvaluator`
  - `NumericToleranceEvaluator`
  - `ToolCallCountEvaluator`
  - `ToolCallSequenceEvaluator`
  - `ToolArgumentEvaluator`
  - `CustomEvaluator`
- Asynchronous task runner (`BenchmarkRunner`) with timeout handling (`asyncio.wait_for`) and retry accounting.
- Structured event logging system (`AgentEvent`, `EventType`, `ToolCallEvent`, `TokenUsage`).
- Metric computation (`SuiteMetrics`, `BenchmarkReport`) with token cost estimation and tool breakdown.
- Multi-format reporting: Rich CLI terminal tables, JSON export/import, and Markdown summaries.
- Typer-based CLI with commands: `run`, `validate`, `list-adapters`, `list-evaluators`, `report`, `init`, `version`.
- YAML and JSON task suite loader and validator (`load_suite`, `save_suite`).
- Comprehensive test suite covering models, adapters, evaluators, runner, reporting, and CLI commands.
- GitHub Actions CI workflow for Python 3.10, 3.11, and 3.12.
