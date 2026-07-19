from __future__ import annotations

import hashlib
import json
import re
import time
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TextIO

SUITE_FILE = Path("suites/micro_model_capabilities.json")
SUITE_ALIASES = {"micro-model", "foundation", "foundation-capabilities"}


@dataclass(frozen=True, slots=True)
class EvalResult:
    status: str
    evaluator: str
    expected: object | None
    observed: str
    normalized_response: str
    failure_codes: list[str]
    strict_pass: bool = False
    normalized_pass: bool = False
    semantic_pass: bool = False
    protocol_pass: bool = False
    manual_review: bool = False


@dataclass(frozen=True, slots=True)
class ExperimentCase:
    id: str
    category: str
    prompt: str
    evaluation: dict[str, Any]
    level: int = 1


@dataclass(frozen=True, slots=True)
class ConversationTurn:
    prompt: str
    evaluation: dict[str, Any]


@dataclass(frozen=True, slots=True)
class ConversationScenario:
    id: str
    category: str
    turns: list[ConversationTurn]


@dataclass(frozen=True, slots=True)
class ExperimentSuite:
    id: str
    version: str
    name: str
    default_model: str
    default_repeat: int
    warmup_prompt: str
    cases: list[ExperimentCase]
    conversation_scenarios: list[ConversationScenario]
    public_name: str = "foundation_capabilities"
    family: str = "qualification"
    legacy_name: str = "micro_model_capabilities@0.1.0"


@dataclass(frozen=True, slots=True)
class ProviderResult:
    response: str
    model: str
    wall_duration_ms: int
    provider_duration_ms: int | None
    output_tokens: int | None
    tokens_per_second: float | None
    error: str | None = None
    provider_observation: dict[str, Any] | None = None


InvokeFn = Callable[[str, list[str], ExperimentCase | None], ProviderResult]


@dataclass(frozen=True, slots=True)
class ExperimentRun:
    path: Path
    status: str
    rows: list[dict[str, Any]]
    total_wall_duration_ms: int

    @property
    def report_path(self) -> Path:
        return self.path / "report.md"

    @property
    def results_path(self) -> Path:
        return self.path / "results.jsonl"


def load_suite(root: Path, suite_name: str) -> ExperimentSuite:
    if suite_name not in SUITE_ALIASES:
        raise RuntimeError(f"Suite inconnue: {suite_name}")
    path = root / SUITE_FILE
    data = json.loads(path.read_text(encoding="utf-8"))
    return ExperimentSuite(
        id=str(data["id"]),
        version=str(data["version"]),
        name=str(data["name"]),
        public_name=str(data.get("public_name", data["name"])),
        family=str(data.get("family", "qualification")),
        legacy_name=str(data.get("legacy_name", data["name"])),
        default_model=str(data["default_model"]),
        default_repeat=int(data["default_repeat"]),
        warmup_prompt=str(data["warmup_prompt"]),
        cases=[
            ExperimentCase(
                id=str(item["id"]),
                category=str(item["category"]),
                level=int(item.get("level", 1)),
                prompt=str(item["prompt"]),
                evaluation=dict(item["evaluation"]),
            )
            for item in data["cases"]
        ],
        conversation_scenarios=[
            ConversationScenario(
                id=str(item["id"]),
                category=str(item["category"]),
                turns=[
                    ConversationTurn(
                        prompt=str(turn["prompt"]),
                        evaluation=dict(turn["evaluation"]),
                    )
                    for turn in item["turns"]
                ],
            )
            for item in data.get("conversation_scenarios", [])
        ],
    )


def normalize_response(
    value: str,
    *,
    case_sensitive: bool = True,
    allow_final_period: bool = False,
) -> str:
    normalized = "\n".join(line.rstrip() for line in value.strip().splitlines()).strip()
    if allow_final_period and normalized.endswith("."):
        normalized = normalized[:-1].rstrip()
    return normalized if case_sensitive else normalized.casefold()


def evaluate_response(response: str, spec: dict[str, Any]) -> EvalResult:
    evaluator = str(spec.get("type", "manual_review"))
    expected = spec.get("expected")
    case_sensitive = bool(spec.get("case_sensitive", True))
    allow_final_period = bool(spec.get("allow_final_period", False))
    observed = response
    normalized = normalize_response(
        response,
        case_sensitive=case_sensitive,
        allow_final_period=allow_final_period,
    )
    expected_text = (
        normalize_response(
            str(expected),
            case_sensitive=case_sensitive,
            allow_final_period=allow_final_period,
        )
        if expected is not None
        else None
    )
    failures: list[str] = []
    strict_pass = False
    normalized_pass = False

    if not response.strip():
        return EvalResult(
            status="failed",
            evaluator=evaluator,
            expected=expected,
            observed=observed,
            normalized_response=normalized,
            failure_codes=["EMPTY_VISIBLE_RESPONSE"],
            strict_pass=False,
            normalized_pass=False,
            semantic_pass=False,
            protocol_pass=False,
            manual_review=False,
        )
    if evaluator == "manual_review":
        return EvalResult(
            status="manual_review",
            evaluator=evaluator,
            expected=expected,
            observed=observed,
            normalized_response=normalized,
            failure_codes=["MANUAL_REVIEW_REQUIRED"],
            strict_pass=False,
            normalized_pass=False,
            semantic_pass=False,
            protocol_pass=False,
            manual_review=True,
        )
    if evaluator in {"exact_match", "normalized_exact_match"}:
        strict_pass = response.strip() == str(expected)
        normalized_pass = expected_text is not None and normalized == expected_text
        evaluator_pass = strict_pass if evaluator == "exact_match" else normalized_pass
        if not evaluator_pass:
            failures.append("WRONG_ANSWER")
        if "\n" in response.strip():
            failures.append("EXTRA_TEXT")
    elif evaluator == "one_of":
        allowed = [str(item) for item in spec.get("allowed", [])]
        normalized_allowed = [
            normalize_response(
                item,
                case_sensitive=case_sensitive,
                allow_final_period=allow_final_period,
            )
            for item in allowed
        ]
        strict_pass = response.strip() in allowed
        normalized_pass = normalized in normalized_allowed
        if normalized not in normalized_allowed:
            failures.append("FORMAT_VIOLATION")
        elif expected_text is not None and normalized != expected_text:
            failures.append("WRONG_ANSWER")
        if not normalized_pass and closed_output_has_extra_text(normalized, normalized_allowed):
            failures.append("EXTRA_TEXT")
    elif evaluator == "regex":
        pattern = str(spec["pattern"])
        strict_pass = re.fullmatch(pattern, response) is not None
        normalized_pass = re.fullmatch(pattern, response.strip()) is not None
        if not normalized_pass:
            failures.append("FORMAT_VIOLATION")
    elif evaluator == "integer_match":
        match = re.fullmatch(r"\s*(-?\d+)\s*\.?\s*", response)
        if not match:
            failures.append("FORMAT_VIOLATION")
        elif expected is None:
            failures.append("MISSING_REQUIRED_FIELD")
        elif int(match.group(1)) != int(expected):
            failures.append("WRONG_ANSWER")
        else:
            strict_pass = response.strip() == str(expected)
            normalized_pass = True
    elif evaluator == "json_parse":
        try:
            json.loads(response)
        except json.JSONDecodeError:
            failures.append("INVALID_JSON")
            if looks_like_json_with_extra_text(response):
                failures.append("EXTRA_TEXT")
        else:
            strict_pass = True
            normalized_pass = True
    elif evaluator == "json_semantic_match":
        try:
            parsed = json.loads(response)
        except json.JSONDecodeError:
            failures.append("INVALID_JSON")
            if looks_like_json_with_extra_text(response):
                failures.append("EXTRA_TEXT")
        else:
            strict_pass = parsed == expected
            normalized_pass = strict_pass
            failures.extend(json_semantic_failures(parsed, expected))
    elif evaluator == "contains_required_terms":
        folded = response.casefold()
        for term in spec.get("terms", []):
            if str(term).casefold() not in folded:
                failures.append("MISSING_REQUIRED_FIELD")
        max_words = spec.get("max_words")
        if isinstance(max_words, int) and len(response.split()) > max_words:
            failures.append("FORMAT_VIOLATION")
        if spec.get("manual_review"):
            failures.append("MANUAL_REVIEW_REQUIRED")
        strict_pass = not [code for code in failures if code != "MANUAL_REVIEW_REQUIRED"]
        normalized_pass = strict_pass
    elif evaluator == "max_word_count":
        max_words = spec.get("max_words")
        if not isinstance(max_words, int):
            failures.append("MISSING_REQUIRED_FIELD")
        elif len(response.split()) > max_words:
            failures.append("FORMAT_VIOLATION")
        else:
            strict_pass = True
            normalized_pass = True
    else:
        failures.append("MANUAL_REVIEW_REQUIRED")

    failures.extend(str(code) for code in spec.get("failure_codes", []) if failures)
    failures = sorted(set(failures))
    semantic_pass = infer_semantic_pass(
        response=response,
        spec=spec,
        failures=failures,
        strict_pass=strict_pass,
        normalized_pass=normalized_pass,
    )
    protocol_pass = infer_protocol_pass(
        evaluator=evaluator,
        failures=failures,
        strict_pass=strict_pass,
        normalized_pass=normalized_pass,
    )
    if failures == ["WRONG_ANSWER"] and semantic_pass and not protocol_pass:
        failures = ["FORMAT_VIOLATION"]
    if not failures:
        status = "passed"
    elif failures == ["MANUAL_REVIEW_REQUIRED"]:
        status = "manual_review"
    else:
        status = "failed"
    return EvalResult(
        status=status,
        evaluator=evaluator,
        expected=expected,
        observed=observed,
        normalized_response=normalized,
        failure_codes=failures,
        strict_pass=strict_pass,
        normalized_pass=normalized_pass,
        semantic_pass=semantic_pass,
        protocol_pass=protocol_pass,
        manual_review="MANUAL_REVIEW_REQUIRED" in failures,
    )


def infer_semantic_pass(
    *,
    response: str,
    spec: dict[str, Any],
    failures: list[str],
    strict_pass: bool,
    normalized_pass: bool,
) -> bool:
    if "MANUAL_REVIEW_REQUIRED" in failures or "HALLUCINATED_INFORMATION" in failures:
        return False
    if strict_pass or normalized_pass:
        return True
    evaluator = str(spec.get("type", "manual_review"))
    expected = spec.get("expected")
    if evaluator in {"exact_match", "normalized_exact_match"}:
        return expected is not None and relaxed_scalar(response) == relaxed_scalar(str(expected))
    if evaluator == "one_of":
        allowed = [relaxed_scalar(str(item)) for item in spec.get("allowed", [])]
        observed = relaxed_scalar(response)
        expected_text = relaxed_scalar(str(expected)) if expected is not None else None
        if expected_text is not None and observed in allowed:
            return observed == expected_text
        return observed in allowed or closed_output_has_extra_text(observed, allowed)
    if evaluator == "integer_match":
        if expected is None:
            return False
        numbers = re.findall(r"-?\d+", response)
        return numbers == [str(int(expected))]
    if evaluator == "contains_required_terms":
        folded = response.casefold()
        return all(str(term).casefold() in folded for term in spec.get("terms", []))
    if evaluator == "max_word_count":
        return "MISSING_REQUIRED_FIELD" not in failures
    return False


def infer_protocol_pass(
    *,
    evaluator: str,
    failures: list[str],
    strict_pass: bool,
    normalized_pass: bool,
) -> bool:
    if "MANUAL_REVIEW_REQUIRED" in failures:
        return False
    if evaluator == "exact_match":
        return strict_pass
    if evaluator == "normalized_exact_match":
        return normalized_pass
    protocol_codes = {
        "EMPTY_VISIBLE_RESPONSE",
        "EXTRA_TEXT",
        "FORMAT_VIOLATION",
        "INVALID_JSON",
    }
    return not any(code in protocol_codes for code in failures)


def relaxed_scalar(value: str) -> str:
    normalized = normalize_response(
        value,
        case_sensitive=False,
        allow_final_period=True,
    )
    return strip_wrapping_quotes(normalized)


def strip_wrapping_quotes(value: str) -> str:
    stripped = value.strip()
    quote_pairs = {('"', '"'), ("'", "'"), ("“", "”"), ("«", "»")}
    changed = True
    while changed and len(stripped) >= 2:
        changed = False
        for left, right in quote_pairs:
            if stripped.startswith(left) and stripped.endswith(right):
                stripped = stripped[1:-1].strip()
                changed = True
                break
    if stripped.endswith("."):
        stripped = stripped[:-1].rstrip()
    return stripped


def closed_output_has_extra_text(value: str, allowed: list[str]) -> bool:
    for item in allowed:
        if value.startswith(f"{item} ") or value.startswith(f"{item},"):
            return True
        if value.startswith(f"{item}:") or value.startswith(f"{item};"):
            return True
    return False


def looks_like_json_with_extra_text(value: str) -> bool:
    stripped = value.strip()
    return ("{" in stripped and "}" in stripped) or ("[" in stripped and "]" in stripped)


def json_semantic_failures(parsed: object, expected: object | None) -> list[str]:
    if parsed == expected:
        return []
    if isinstance(expected, dict) and isinstance(parsed, dict):
        failures: list[str] = []
        for key, expected_value in expected.items():
            if key not in parsed:
                failures.append("MISSING_REQUIRED_FIELD")
                continue
            if not same_json_type(parsed[key], expected_value):
                failures.append("WRONG_FIELD_TYPE")
            elif parsed[key] != expected_value:
                failures.append("WRONG_ANSWER")
        for key in parsed:
            if key not in expected:
                failures.append("EXTRA_TEXT")
        return failures or ["WRONG_ANSWER"]
    if type(parsed) is not type(expected):
        return ["WRONG_FIELD_TYPE"]
    return ["WRONG_ANSWER"]


def same_json_type(observed: object, expected: object) -> bool:
    if isinstance(expected, bool):
        return isinstance(observed, bool)
    if isinstance(expected, int) and not isinstance(expected, bool):
        return isinstance(observed, int) and not isinstance(observed, bool)
    if expected is None:
        return observed is None
    return isinstance(observed, type(expected))


def configuration_fingerprint(configuration: dict[str, Any]) -> str:
    canonical = json.dumps(
        configuration,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:8]


def build_run_id(
    *,
    configuration: dict[str, Any],
    timestamp: str,
    fingerprint: str,
) -> str:
    suite = slugify_run_part(str(configuration["suite_public_name"]).replace("_capabilities", ""))
    provider = slugify_run_part(str(configuration["provider"]))
    model = slugify_run_part(str(configuration["model"]))
    repeat = int(configuration["repeat"])
    temperature = format_temperature(float(configuration["temperature"]))
    conversation = "conv" if configuration["conversation_scenarios"] == "enabled" else "noconv"
    filters = run_filter_part(configuration)
    parts = [suite, provider, model, f"r{repeat}", f"t{temperature}", conversation]
    if filters:
        parts.append(filters)
    parts.extend([timestamp, f"cfg-{fingerprint}"])
    return "--".join(parts)


def slugify_run_part(value: str) -> str:
    text = value.strip().casefold().replace(":", "-").replace("_", "-")
    text = re.sub(r"[^a-z0-9.-]+", "-", text)
    return text.strip("-") or "unknown"


def format_temperature(value: float) -> str:
    formatted = f"{value:g}"
    return formatted.replace(".", "p").replace("-", "m")


def run_filter_part(configuration: dict[str, Any]) -> str:
    parts: list[str] = []
    if configuration.get("case_filter"):
        parts.append("cases")
    if configuration.get("category_filter"):
        parts.append("cats")
    return "-".join(parts)


def run_micro_experiment(
    *,
    root: Path,
    suite: ExperimentSuite,
    output_root: Path,
    model: str,
    provider: str,
    model_identity: dict[str, object] | None = None,
    repeat: int,
    timeout: int,
    temperature: float,
    generation_options: dict[str, Any] | None = None,
    invoke: InvokeFn,
    include_conversation: bool = True,
    case_ids: set[str] | None = None,
    categories: set[str] | None = None,
    output: TextIO | None = None,
) -> ExperimentRun:
    started = datetime.now(UTC)
    total_started = time.perf_counter()
    selected_cases = filter_cases(suite.cases, case_ids=case_ids, categories=categories)
    selected_scenarios = (
        filter_scenarios(suite.conversation_scenarios, categories=categories)
        if include_conversation and case_ids is None
        else []
    )
    total_items = repeat * (
        len(selected_cases) + sum(len(scenario.turns) for scenario in selected_scenarios)
    )
    configuration_base = {
        "suite": suite.name,
        "suite_id": suite.id,
        "suite_public_name": suite.public_name,
        "suite_family": suite.family,
        "suite_legacy_name": suite.legacy_name,
        "provider": provider,
        "model": model,
        "model_identity": model_identity,
        "repeat": repeat,
        "timeout_seconds": timeout,
        "timeout_semantics": "urllib socket operation timeout per provider invocation",
        "temperature": temperature,
        "case_filter": sorted(case_ids) if case_ids else None,
        "category_filter": sorted(categories) if categories else None,
        "conversation_scenarios": "enabled" if selected_scenarios else "disabled",
        "generation_options": generation_options or {"temperature": temperature},
    }
    fingerprint = configuration_fingerprint(configuration_base)
    run_id = build_run_id(
        configuration=configuration_base,
        timestamp=started.strftime("%Y%m%dT%H%M%SZ"),
        fingerprint=fingerprint,
    )
    run_dir = output_root / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    raw_dir = run_dir / "raw"
    raw_dir.mkdir()
    results_path = run_dir / "results.jsonl"
    results_path.write_text("", encoding="utf-8")
    configuration = {
        **configuration_base,
        "started_at": started.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "configuration_fingerprint": fingerprint,
        "run_id": run_id,
    }
    (run_dir / "configuration.json").write_text(
        json.dumps(configuration, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    emit_header(
        output,
        suite=suite,
        model=model,
        repeat=repeat,
        cases=len(selected_cases),
        conversation_scenarios=len(selected_scenarios),
        run_dir=run_dir,
    )

    warmup_ms = 0
    warmup = ProviderResult("", model, 0, None, None, None, error=None)
    rows: list[dict[str, Any]] = []
    run_status = "completed"
    completed_count = 0

    try:
        emit(output, "[warmup] running...")
        warmup_started = time.perf_counter()
        warmup = invoke(suite.warmup_prompt, [], None)
        warmup_ms = int((time.perf_counter() - warmup_started) * 1000)
        emit(output, f"[warmup] completed in {format_ms(warmup_ms)}")

        for case in selected_cases:
            for repetition in range(1, repeat + 1):
                completed_count += 1
                row = run_one_case_with_progress(
                    index=completed_count,
                    total=total_items,
                    suite=suite,
                    case=case,
                    repetition=repetition,
                    repeat=repeat,
                    provider=provider,
                    model=model,
                    invoke=invoke,
                    history=[],
                    raw_dir=raw_dir,
                    output=output,
                )
                rows.append(row)
                append_jsonl(results_path, row)

        for scenario in selected_scenarios:
            history: list[str] = []
            for repetition in range(1, repeat + 1):
                history.clear()
                for turn_index, turn in enumerate(scenario.turns, start=1):
                    completed_count += 1
                    case = ExperimentCase(
                        id=f"{scenario.id}.turn_{turn_index}",
                        category=scenario.category,
                        level=turn_index,
                        prompt=turn.prompt,
                        evaluation=turn.evaluation,
                    )
                    row = run_one_case_with_progress(
                        index=completed_count,
                        total=total_items,
                        suite=suite,
                        case=case,
                        repetition=repetition,
                        repeat=repeat,
                        provider=provider,
                        model=model,
                        invoke=invoke,
                        history=history,
                        raw_dir=raw_dir,
                        output=output,
                    )
                    rows.append(row)
                    append_jsonl(results_path, row)
                    history.extend(
                        [
                            f"Utilisateur: {turn.prompt}",
                            f"Assistant: {rows[-1]['response']}",
                        ]
                    )
    except KeyboardInterrupt:
        run_status = "interrupted"
        emit(output, "")
        emit(output, f"[probe] experiment interrupted; partial run: {run_dir}")
    ended = datetime.now(UTC)
    total_wall_ms = int((time.perf_counter() - total_started) * 1000)
    manifest = {
        "kind": "probe-qualification-experiment",
        "status": run_status,
        "configuration": configuration,
        "started_at": started.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "ended_at": ended.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "total_wall_duration_ms": total_wall_ms,
        "warmup": {
            "wall_duration_ms": warmup_ms,
            "provider_duration_ms": warmup.provider_duration_ms,
            "provider_error": warmup.error,
            "response": warmup.response,
        },
        "result_count": len(rows),
        "planned_result_count": total_items,
        "artifacts": ["configuration.json", "manifest.json", "results.jsonl", "report.md", "raw/"],
    }
    (run_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    write_report(run_dir / "report.md", configuration=configuration, rows=rows)
    emit_summary(output, run_dir=run_dir, rows=rows, total_wall_ms=total_wall_ms)
    return ExperimentRun(
        path=run_dir,
        status=run_status,
        rows=rows,
        total_wall_duration_ms=total_wall_ms,
    )


def filter_cases(
    cases: list[ExperimentCase],
    *,
    case_ids: set[str] | None,
    categories: set[str] | None,
) -> list[ExperimentCase]:
    selected = cases
    if case_ids:
        selected = [case for case in selected if case.id in case_ids]
        missing = sorted(case_ids - {case.id for case in selected})
        if missing:
            raise RuntimeError(f"Case introuvable: {', '.join(missing)}")
    if categories:
        selected = [case for case in selected if case.category in categories]
    return selected


def filter_scenarios(
    scenarios: list[ConversationScenario],
    *,
    categories: set[str] | None,
) -> list[ConversationScenario]:
    if not categories:
        return scenarios
    return [scenario for scenario in scenarios if scenario.category in categories]


def format_suite_label(value: str) -> str:
    return value.replace("_", " ").replace("-", " ")


def emit_header(
    output: TextIO | None,
    *,
    suite: ExperimentSuite,
    model: str,
    repeat: int,
    cases: int,
    conversation_scenarios: int,
    run_dir: Path,
) -> None:
    scenario_status = "disabled" if conversation_scenarios == 0 else str(conversation_scenarios)
    emit(output, f"Probe {format_suite_label(suite.public_name)} experiment")
    emit(output, f"suite: {suite.name}")
    emit(output, f"public suite: {suite.public_name}")
    emit(output, f"family: {suite.family}")
    emit(output, f"model: {model}")
    emit(output, f"repeat: {repeat}")
    emit(output, f"cases: {cases}")
    emit(output, f"conversation scenarios: {scenario_status}")
    emit(output, f"run: {run_dir}")


def run_one_case_with_progress(
    *,
    index: int,
    total: int,
    suite: ExperimentSuite,
    case: ExperimentCase,
    repetition: int,
    repeat: int,
    provider: str,
    model: str,
    invoke: InvokeFn,
    history: list[str],
    raw_dir: Path,
    output: TextIO | None,
) -> dict[str, Any]:
    prefix = f"[{index}/{total}] {case.id} [run {repetition}/{repeat}]"
    emit(output, f"{prefix} ...")
    row = execute_case(
        suite=suite,
        case=case,
        repetition=repetition,
        provider=provider,
        model=model,
        invoke=invoke,
        history=history,
        raw_dir=raw_dir,
    )
    status = progress_status(row)
    if row["error"]:
        emit(output, f"{prefix} {status} {error_summary(row)}")
    else:
        emit(output, f"{prefix} {status} {format_ms(int(row['wall_duration_ms']))}")
    return row


def progress_status(row: dict[str, Any]) -> str:
    if row["error"]:
        return "ERROR"
    status = str(row["evaluation"]["status"])
    if status == "passed":
        return "PASS"
    if status == "manual_review":
        return "MANUAL"
    return "FAIL"


def error_summary(row: dict[str, Any]) -> str:
    codes = row["evaluation"]["failure_codes"]
    code = str(codes[0]).lower() if codes else "provider_error"
    message = str(row["error"] or "").strip()
    if code == "timeout":
        return message or "timeout"
    return f"{code}: {message}" if message else code


def emit_summary(
    output: TextIO | None,
    *,
    run_dir: Path,
    rows: list[dict[str, Any]],
    total_wall_ms: int,
) -> None:
    passed = sum(1 for row in rows if row["evaluation"]["status"] == "passed")
    manual = sum(1 for row in rows if row["evaluation"]["manual_review"])
    errors = sum(1 for row in rows if row["error"])
    failed = sum(1 for row in rows if row["evaluation"]["status"] == "failed" and not row["error"])
    emit(output, f"completed: {len(rows)}")
    emit(output, f"passed: {passed}")
    emit(output, f"failed: {failed}")
    emit(output, f"manual review: {manual}")
    emit(output, f"errors: {errors}")
    emit(output, f"duration: {format_ms(total_wall_ms)}")
    emit(output, f"report: {run_dir / 'report.md'}")


def emit(output: TextIO | None, message: str) -> None:
    if output is None:
        return
    print(message, file=output, flush=True)


def format_ms(value: int) -> str:
    return f"{value / 1000:.2f}s"


def execute_case(
    *,
    suite: ExperimentSuite,
    case: ExperimentCase,
    repetition: int,
    provider: str,
    model: str,
    invoke: InvokeFn,
    history: list[str],
    raw_dir: Path,
) -> dict[str, Any]:
    started = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        result = invoke(case.prompt, history, case)
    except KeyboardInterrupt:
        raise
    except TimeoutError as exc:
        result = ProviderResult(
            response="",
            model=model,
            wall_duration_ms=0,
            provider_duration_ms=None,
            output_tokens=None,
            tokens_per_second=None,
            error=f"timeout: {exc}",
        )
    except Exception as exc:
        result = ProviderResult(
            response="",
            model=model,
            wall_duration_ms=0,
            provider_duration_ms=None,
            output_tokens=None,
            tokens_per_second=None,
            error=f"{type(exc).__name__}: {exc}",
        )
    ended = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    raw_name = f"{case.id}-{repetition:03d}.txt".replace("/", "_")
    raw_dir.mkdir(parents=True, exist_ok=True)
    (raw_dir / raw_name).write_text(result.response, encoding="utf-8")
    evaluation = (
        EvalResult(
            status="error",
            evaluator=str(case.evaluation.get("type", "unknown")),
            expected=case.evaluation.get("expected"),
            observed=result.response,
            normalized_response=normalize_response(result.response),
            failure_codes=["PROVIDER_ERROR"],
            strict_pass=False,
            normalized_pass=False,
        )
        if result.error
        else evaluate_response(result.response, case.evaluation)
    )
    if not result.error:
        evaluation = qualify_empty_visible_response(evaluation, result.provider_observation)
    if result.error and "timeout" in result.error.casefold():
        evaluation = EvalResult(
            status="error",
            evaluator=evaluation.evaluator,
            expected=evaluation.expected,
            observed=evaluation.observed,
            normalized_response=evaluation.normalized_response,
            failure_codes=["TIMEOUT"],
            strict_pass=False,
            normalized_pass=False,
            semantic_pass=False,
            protocol_pass=False,
        )
    return {
        "suite": suite.name,
        "suite_id": suite.id,
        "suite_public_name": suite.public_name,
        "suite_family": suite.family,
        "case_id": case.id,
        "category": case.category,
        "level": case.level,
        "repetition": repetition,
        "provider": provider,
        "model": result.model or model,
        "prompt": case.prompt,
        "response": result.response,
        "raw_response": result.response,
        "normalized_response": evaluation.normalized_response,
        "started_at": started,
        "ended_at": ended,
        "wall_duration_ms": result.wall_duration_ms,
        "provider_duration_ms": result.provider_duration_ms,
        "input_tokens": None,
        "output_tokens": result.output_tokens,
        "tokens_per_second": result.tokens_per_second,
        "provider_observation": result.provider_observation,
        "response_size_bytes": len(result.response.encode("utf-8")),
        "retries": 0,
        "raw_path": f"raw/{raw_name}",
        "error": result.error,
        "evaluation": asdict(evaluation),
    }


def qualify_empty_visible_response(
    evaluation: EvalResult,
    provider_observation: dict[str, Any] | None,
) -> EvalResult:
    if "EMPTY_VISIBLE_RESPONSE" not in evaluation.failure_codes:
        return evaluation
    codes = set(evaluation.failure_codes)
    if provider_observation:
        if provider_observation.get("thinking_without_final_answer"):
            codes.add("THINKING_WITHOUT_FINAL_ANSWER")
        if provider_observation.get("generated_tokens_without_visible_content"):
            codes.add("GENERATED_TOKENS_WITHOUT_VISIBLE_CONTENT")
    return EvalResult(
        status=evaluation.status,
        evaluator=evaluation.evaluator,
        expected=evaluation.expected,
        observed=evaluation.observed,
        normalized_response=evaluation.normalized_response,
        failure_codes=sorted(codes),
        strict_pass=evaluation.strict_pass,
        normalized_pass=evaluation.normalized_pass,
        semantic_pass=evaluation.semantic_pass,
        protocol_pass=evaluation.protocol_pass,
        manual_review=evaluation.manual_review,
    )


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )


def append_jsonl(path: Path, row: dict[str, Any]) -> None:
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(row, ensure_ascii=False) + "\n")
        file.flush()


def write_report(path: Path, *, configuration: dict[str, Any], rows: list[dict[str, Any]]) -> None:
    by_category: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_category[str(row["category"])].append(row)
    lines = [
        f"# {report_title(configuration)}",
        "",
        "## Configuration",
        "",
    ]
    for key, value in configuration.items():
        lines.append(f"- {key}: `{value}`")
    lines.extend(["", "## Executive summary", ""])
    total = len(rows)
    passed = sum(1 for row in rows if row["evaluation"]["status"] == "passed")
    manual = sum(1 for row in rows if row["evaluation"]["manual_review"])
    errors = sum(1 for row in rows if row["error"])
    lines.extend(
        [
            f"- Executions: {total}",
            f"- Passed deterministic checks: {passed}/{total}",
            f"- Semantically correct deterministic outputs: {semantic_pass_count(rows)}/{total}",
            f"- Protocol-compliant deterministic outputs: {protocol_pass_count(rows)}/{total}",
            f"- Manual review required: {manual}",
            f"- Provider errors: {errors}",
            "",
            "These observations are situated: in this suite and with this configuration.",
            "They are not a benchmark score or a model ranking.",
            "",
            "## Results by category",
            "",
            "| Category | Cases | Successes | Total | Strict | Normalized | Semantic | "
            "Protocol | Status |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
        ]
    )
    category_statuses: dict[str, str] = {}
    for category, category_rows in sorted(by_category.items()):
        category_passed = sum(1 for row in category_rows if row["evaluation"]["status"] == "passed")
        strict_passed = sum(1 for row in category_rows if row["evaluation"]["strict_pass"])
        normalized_passed = sum(1 for row in category_rows if row["evaluation"]["normalized_pass"])
        semantic_passed = semantic_pass_count(category_rows)
        protocol_passed = protocol_pass_count(category_rows)
        category_total = len(category_rows)
        case_count = len({row["case_id"] for row in category_rows})
        status = classify_category(category_passed, category_total)
        category_statuses[category] = status
        strict_rate = (strict_passed / category_total * 100) if category_total else 0
        normalized_rate = (normalized_passed / category_total * 100) if category_total else 0
        semantic_rate = (semantic_passed / category_total * 100) if category_total else 0
        protocol_rate = (protocol_passed / category_total * 100) if category_total else 0
        lines.append(
            f"| {category} | {case_count} | {category_passed} | {category_total} | "
            f"{strict_rate:.0f}% | {normalized_rate:.0f}% | {semantic_rate:.0f}% | "
            f"{protocol_rate:.0f}% | {status} |"
        )
    lines.extend(["", "## Behavioral failure profile", ""])
    add_behavioral_profile(lines, rows)
    lines.extend(["", "## Empty visible response diagnostics", ""])
    add_empty_response_diagnostics(lines, rows)
    lines.extend(["", "## Reliable capabilities", ""])
    write_status_section(lines, category_statuses, "reliable_candidate")
    lines.extend(["", "## Unstable capabilities", ""])
    write_status_section(lines, category_statuses, "unstable")
    lines.extend(["", "## Systematic failures", ""])
    write_status_section(lines, category_statuses, "unsupported_by_current_evidence")
    lines.extend(["", "## Hallucination observations", ""])
    add_failure_notes(lines, rows, "HALLUCINATED_INFORMATION")
    lines.extend(["", "## Structured-output observations", ""])
    add_category_notes(lines, rows, "structured_output")
    lines.extend(["", "## Conversation-memory observations", ""])
    add_category_notes(lines, rows, "conversation_memory")
    lines.extend(["", "## Prompt-form sensitivity", ""])
    add_category_notes(lines, rows, "prompt_form_sensitivity")
    lines.extend(["", "## Performance", ""])
    durations = [row["wall_duration_ms"] for row in rows if row["wall_duration_ms"] is not None]
    if durations:
        midpoint = len(durations) // 2
        lines.append(f"- Median-ish wall duration sample: {sorted(durations)[midpoint]} ms")
        lines.append(f"- Fastest execution: {min(durations)} ms")
        lines.append(f"- Slowest execution: {max(durations)} ms")
    sizes = [row["response_size_bytes"] for row in rows if row["response_size_bytes"] is not None]
    if sizes:
        lines.append(f"- Median-ish response size sample: {sorted(sizes)[len(sizes) // 2]} bytes")
    lines.extend(["", "## Candidate uses", ""])
    for use, category in candidate_uses().items():
        status = category_statuses.get(category, "manual_review")
        lines.append(f"- {use}: {status}; compare with a deterministic implementation first.")
    lines.extend(["", "## Uses not supported by current evidence", ""])
    lines.append("- No use is declared supported automatically by this report.")
    lines.extend(
        [
            "",
            "## Raw artifacts",
            "",
            "- `results.jsonl`",
            "- `configuration.json`",
            "- `raw/`",
        ]
    )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def report_title(configuration: dict[str, Any]) -> str:
    public_name = str(configuration.get("suite_public_name") or "micro_model_capabilities")
    if public_name == "foundation_capabilities":
        return "Foundation Capabilities Suite report"
    return f"{format_suite_label(public_name).title()} report"


def semantic_pass_count(rows: list[dict[str, Any]]) -> int:
    return sum(1 for row in rows if row["evaluation"].get("semantic_pass"))


def protocol_pass_count(rows: list[dict[str, Any]]) -> int:
    return sum(1 for row in rows if row["evaluation"].get("protocol_pass"))


def add_behavioral_profile(lines: list[str], rows: list[dict[str, Any]]) -> None:
    profile = behavioral_failure_counts(rows)
    if not profile:
        lines.append("- No deterministic failures in this run.")
        return
    labels = {
        "protocol_violations": "Protocol violations",
        "semantic_failures": "Semantic failures",
        "hallucinations": "Hallucinations",
        "structured_output_failures": "Structured output failures",
        "provider_errors": "Provider errors",
    }
    max_count = max(profile.values())
    for key in [
        "protocol_violations",
        "semantic_failures",
        "hallucinations",
        "structured_output_failures",
        "provider_errors",
    ]:
        count = profile.get(key, 0)
        bar = behavior_bar(count, max_count)
        lines.append(f"- {labels[key]}: `{count}` {bar}")


def behavioral_failure_counts(rows: list[dict[str, Any]]) -> Counter[str]:
    profile: Counter[str] = Counter()
    for row in rows:
        evaluation = row["evaluation"]
        status = str(evaluation["status"])
        if status in {"passed", "manual_review"}:
            continue
        codes = {str(code) for code in evaluation["failure_codes"]}
        if row["error"]:
            profile["provider_errors"] += 1
        if codes & {"EMPTY_VISIBLE_RESPONSE", "EXTRA_TEXT", "FORMAT_VIOLATION", "INVALID_JSON"}:
            profile["protocol_violations"] += 1
        if not evaluation.get("semantic_pass") and codes & {
            "WRONG_ANSWER",
            "MISSING_REQUIRED_FIELD",
            "WRONG_FIELD_TYPE",
        }:
            profile["semantic_failures"] += 1
        if "HALLUCINATED_INFORMATION" in codes:
            profile["hallucinations"] += 1
        if str(evaluation["evaluator"]).startswith("json_") and status == "failed":
            profile["structured_output_failures"] += 1
    return profile


def behavior_bar(count: int, max_count: int) -> str:
    if count <= 0 or max_count <= 0:
        return ""
    width = max(1, round(count / max_count * 20))
    return "█" * width


def add_empty_response_diagnostics(lines: list[str], rows: list[dict[str, Any]]) -> None:
    empty_rows = [
        row for row in rows if "EMPTY_VISIBLE_RESPONSE" in row["evaluation"]["failure_codes"]
    ]
    if not empty_rows:
        lines.append("- No empty visible responses in this run.")
        return
    provider_errors = sum(1 for row in empty_rows if row["error"])
    timeouts = sum(1 for row in empty_rows if "TIMEOUT" in row["evaluation"]["failure_codes"])
    generated_without_content = sum(
        1
        for row in empty_rows
        if (row.get("provider_observation") or {}).get("generated_tokens_without_visible_content")
    )
    thinking_without_final = sum(
        1
        for row in empty_rows
        if (row.get("provider_observation") or {}).get("thinking_without_final_answer")
    )
    no_generated_tokens = sum(
        1
        for row in empty_rows
        if (row.get("provider_observation") or {}).get("generated_tokens") == 0
    )
    unknown_provider_detail = sum(1 for row in empty_rows if not row.get("provider_observation"))
    lines.extend(
        [
            f"- Empty visible responses: {len(empty_rows)}",
            f"- Provider errors among them: {provider_errors}",
            f"- Timeouts among them: {timeouts}",
            f"- Generated tokens but no visible content: {generated_without_content}",
            f"- Thinking present without final answer: {thinking_without_final}",
            f"- Provider reported zero generated tokens: {no_generated_tokens}",
            f"- Missing provider observation detail: {unknown_provider_detail}",
        ]
    )


def classify_category(passed: int, total: int) -> str:
    if total == 0:
        return "manual_review"
    if passed == total:
        return "reliable_candidate"
    if passed == 0:
        return "unsupported_by_current_evidence"
    return "unstable"


def write_status_section(lines: list[str], statuses: dict[str, str], status: str) -> None:
    matches = [category for category, value in sorted(statuses.items()) if value == status]
    if not matches:
        lines.append("- None in this run.")
    else:
        lines.extend(f"- {category}" for category in matches)


def add_failure_notes(lines: list[str], rows: list[dict[str, Any]], code: str) -> None:
    matches = [row for row in rows if code in row["evaluation"]["failure_codes"]]
    if not matches:
        lines.append("- No automatically detected occurrences.")
    else:
        counter = Counter(str(row["case_id"]) for row in matches)
        lines.extend(f"- `{case_id}`: {count} occurrence(s)" for case_id, count in counter.items())


def add_category_notes(lines: list[str], rows: list[dict[str, Any]], category: str) -> None:
    matches = [row for row in rows if row["category"] == category]
    if not matches:
        lines.append("- No rows for this category.")
        return
    for row in matches[:12]:
        lines.append(
            f"- `{row['case_id']}` repetition {row['repetition']}: "
            f"{row['evaluation']['status']} "
            f"({', '.join(row['evaluation']['failure_codes']) or 'ok'})"
        )


def candidate_uses() -> dict[str, str]:
    return {
        "détection de langue": "language_detection",
        "classification binaire très simple": "classification",
        "routage d'intention": "classification",
        "extraction d'une valeur explicite": "extraction",
        "détection de motifs textuels": "classification",
        "transformation de texte": "text_transformation",
        "normalisation légère": "text_transformation",
        "génération de JSON minimal": "structured_output",
        "validation sémantique": "structured_output",
        "résumé": "summary",
        "dialogue général": "conversation_memory",
        "conservation de contexte": "conversation_memory",
        "réponse factuelle": "elementary_knowledge",
        "garde-fou contre l'hallucination": "hallucination_resistance",
    }
