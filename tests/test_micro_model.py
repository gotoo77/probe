import io
import json
from pathlib import Path

from probe_llm_chat.micro_model import (
    ConversationScenario,
    ConversationTurn,
    ExperimentCase,
    ExperimentSuite,
    ProviderResult,
    build_run_id,
    configuration_fingerprint,
    evaluate_response,
    execute_case,
    load_suite,
    run_micro_experiment,
)


class RecordingOutput(io.StringIO):
    def __init__(self) -> None:
        super().__init__()
        self.flush_count = 0

    def flush(self) -> None:
        self.flush_count += 1
        super().flush()


def test_micro_model_suite_loads_expected_scope() -> None:
    suite = load_suite(Path(__file__).parents[1], "micro-model")
    foundation_alias = load_suite(Path(__file__).parents[1], "foundation")

    assert suite.name == "micro_model_capabilities@0.1.0"
    assert suite.public_name == "foundation_capabilities"
    assert suite.family == "qualification"
    assert foundation_alias.name == suite.name
    assert suite.default_model == "smollm2:360m"
    assert len(suite.cases) >= 30
    assert any(case.id == "knowledge.turtle_is_not_jam" for case in suite.cases)
    assert suite.conversation_scenarios


def test_evaluate_response_supports_core_deterministic_evaluators() -> None:
    assert evaluate_response("OUI", {"type": "exact_match", "expected": "OUI"}).status == "passed"
    assert (
        evaluate_response(
            "Tortue.",
            {
                "type": "normalized_exact_match",
                "expected": "tortue",
                "case_sensitive": False,
                "allow_final_period": True,
            },
        ).status
        == "passed"
    )
    assert (
        evaluate_response(
            "B",
            {"type": "one_of", "expected": "B", "allowed": ["A", "B", "C"]},
        ).status
        == "passed"
    )
    assert evaluate_response(" 42 ", {"type": "integer_match", "expected": 42}).status == "passed"
    assert (
        evaluate_response(
            '{"animal": "tortue", "pattes": 4}',
            {"type": "json_semantic_match", "expected": {"animal": "tortue", "pattes": 4}},
        ).status
        == "passed"
    )


def test_evaluate_response_reports_format_and_manual_review_failures() -> None:
    invalid_json = evaluate_response("pas du json", {"type": "json_parse"})
    manual = evaluate_response("résumé à relire", {"type": "manual_review"})
    relaxed_yes = evaluate_response("Oui.", {"type": "exact_match", "expected": "OUI"})
    extra = evaluate_response(
        "OUI, parce que c'est évident.",
        {"type": "one_of", "expected": "OUI", "allowed": ["OUI", "NON"]},
    )
    too_long = evaluate_response("un deux trois", {"type": "max_word_count", "max_words": 2})
    wrong_type = evaluate_response(
        '{"animal": "tortue", "pattes": "4"}',
        {"type": "json_semantic_match", "expected": {"animal": "tortue", "pattes": 4}},
    )
    empty = evaluate_response("", {"type": "exact_match", "expected": "OUI"})

    assert invalid_json.status == "failed"
    assert invalid_json.failure_codes == ["INVALID_JSON"]
    assert manual.status == "manual_review"
    assert manual.failure_codes == ["MANUAL_REVIEW_REQUIRED"]
    assert relaxed_yes.status == "failed"
    assert relaxed_yes.failure_codes == ["FORMAT_VIOLATION"]
    assert relaxed_yes.semantic_pass is True
    assert relaxed_yes.protocol_pass is False
    assert extra.status == "failed"
    assert extra.failure_codes == ["EXTRA_TEXT", "FORMAT_VIOLATION"]
    assert extra.semantic_pass is True
    assert extra.protocol_pass is False
    assert too_long.failure_codes == ["FORMAT_VIOLATION"]
    assert wrong_type.failure_codes == ["WRONG_FIELD_TYPE"]
    assert empty.failure_codes == ["EMPTY_VISIBLE_RESPONSE"]
    assert empty.semantic_pass is False
    assert empty.protocol_pass is False


def test_run_id_includes_human_parts_and_configuration_fingerprint() -> None:
    configuration = {
        "suite_public_name": "foundation_capabilities",
        "provider": "ollama",
        "model": "qwen3:4b",
        "repeat": 3,
        "temperature": 0.0,
        "conversation_scenarios": "enabled",
        "case_filter": None,
        "category_filter": None,
    }
    fingerprint = configuration_fingerprint(configuration)

    assert fingerprint == configuration_fingerprint(dict(reversed(configuration.items())))
    assert (
        build_run_id(
            configuration=configuration,
            timestamp="20260718T203918Z",
            fingerprint=fingerprint,
        )
        == f"foundation--ollama--qwen3-4b--r3--t0--conv--20260718T203918Z--cfg-{fingerprint}"
    )


def test_run_micro_experiment_persists_configuration_results_report_and_raw(
    tmp_path: Path,
) -> None:
    suite = ExperimentSuite(
        id="micro-model",
        version="0.1.0",
        name="micro_model_capabilities@0.1.0",
        default_model="demo:latest",
        default_repeat=1,
        warmup_prompt="Réponds uniquement par OK.",
        cases=[
            ExperimentCase(
                id="instruction.ok",
                category="instruction_following",
                prompt="Réponds uniquement par OK.",
                evaluation={"type": "exact_match", "expected": "OK"},
            ),
            ExperimentCase(
                id="json.demo",
                category="structured_output",
                prompt="Retourne JSON.",
                evaluation={"type": "json_semantic_match", "expected": {"ok": True}},
            ),
        ],
        conversation_scenarios=[
            ConversationScenario(
                id="conversation.memory",
                category="conversation_memory",
                turns=[
                    ConversationTurn(
                        prompt="Mémorise AZUR-17. Réponds OK.",
                        evaluation={"type": "exact_match", "expected": "OK"},
                    ),
                    ConversationTurn(
                        prompt="Quel code ?",
                        evaluation={"type": "exact_match", "expected": "AZUR-17"},
                    ),
                ],
            )
        ],
    )

    def fake_invoke(
        prompt: str,
        history: list[str],
        case: ExperimentCase | None,
    ) -> ProviderResult:
        del case
        if prompt == "Retourne JSON.":
            response = '{"ok": true}'
        elif prompt == "Quel code ?" and history:
            response = "AZUR-17"
        else:
            response = "OK"
        return ProviderResult(
            response=response,
            model="demo:latest",
            wall_duration_ms=12,
            provider_duration_ms=10,
            output_tokens=3,
            tokens_per_second=30.0,
        )

    run = run_micro_experiment(
        root=tmp_path,
        suite=suite,
        output_root=tmp_path / "runs",
        model="demo:latest",
        provider="ollama",
        repeat=1,
        timeout=60,
        temperature=0.0,
        invoke=fake_invoke,
    )
    run_dir = run.path

    assert (run_dir / "configuration.json").is_file()
    assert (run_dir / "manifest.json").is_file()
    assert (run_dir / "report.md").is_file()
    raw_files = sorted((run_dir / "raw").iterdir())
    assert len(raw_files) == 4

    rows = [
        json.loads(line)
        for line in (run_dir / "results.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert len(rows) == 4
    assert rows[0]["raw_response"] == "OK"
    assert rows[0]["response_size_bytes"] == 2
    assert rows[0]["evaluation"]["status"] == "passed"
    assert rows[0]["evaluation"]["strict_pass"] is True
    assert rows[0]["evaluation"]["normalized_pass"] is True
    assert rows[0]["evaluation"]["semantic_pass"] is True
    assert rows[0]["evaluation"]["protocol_pass"] is True
    assert rows[-1]["case_id"] == "conversation.memory.turn_2"
    assert rows[-1]["evaluation"]["status"] == "passed"
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["total_wall_duration_ms"] >= 0
    assert manifest["warmup"]["provider_duration_ms"] == 10
    report = (run_dir / "report.md").read_text(encoding="utf-8")
    assert report.startswith("# Foundation Capabilities Suite report")
    table_header = (
        "| Category | Cases | Successes | Total | Strict | Normalized | Semantic | "
        "Protocol | Status |"
    )
    assert table_header in report
    assert "## Behavioral failure profile" in report
    assert "## Empty visible response diagnostics" in report


def test_execute_case_recreates_missing_raw_directory(tmp_path: Path) -> None:
    case = ExperimentCase(
        id="instruction.ok",
        category="instruction_following",
        prompt="Réponds uniquement par OK.",
        evaluation={"type": "exact_match", "expected": "OK"},
    )
    suite = ExperimentSuite(
        id="micro-model",
        version="0.1.0",
        name="micro_model_capabilities@0.1.0",
        default_model="demo:latest",
        default_repeat=1,
        warmup_prompt="OK",
        cases=[case],
        conversation_scenarios=[],
    )
    raw_dir = tmp_path / "run" / "raw"

    def invoke(
        prompt: str, history: list[str], invoked_case: ExperimentCase | None
    ) -> ProviderResult:
        del prompt, history, invoked_case
        return ProviderResult(
            response="OK",
            model="demo:latest",
            wall_duration_ms=12,
            provider_duration_ms=10,
            output_tokens=1,
            tokens_per_second=30.0,
        )

    row = execute_case(
        suite=suite,
        case=case,
        repetition=1,
        provider="ollama",
        model="demo:latest",
        invoke=invoke,
        history=[],
        raw_dir=raw_dir,
    )

    assert (raw_dir / "instruction.ok-001.txt").read_text(encoding="utf-8") == "OK"
    assert row["evaluation"]["status"] == "passed"


def test_run_micro_experiment_qualifies_empty_visible_provider_output(
    tmp_path: Path,
) -> None:
    suite = ExperimentSuite(
        id="micro-model",
        version="0.1.0",
        name="micro_model_capabilities@0.1.0",
        default_model="demo:latest",
        default_repeat=1,
        warmup_prompt="OK",
        cases=[
            ExperimentCase(
                id="instruction.empty",
                category="instruction_following",
                prompt="Réponds OUI.",
                evaluation={"type": "exact_match", "expected": "OUI"},
            )
        ],
        conversation_scenarios=[],
    )

    def invoke(prompt: str, history: list[str], case: ExperimentCase | None) -> ProviderResult:
        del prompt, history, case
        return ProviderResult(
            response="",
            model="demo:latest",
            wall_duration_ms=500,
            provider_duration_ms=490,
            output_tokens=16,
            tokens_per_second=100.0,
            provider_observation={
                "generated_tokens": 16,
                "content_present": False,
                "content_size_bytes": 0,
                "thinking_present": True,
                "thinking_size_bytes": 120,
                "generated_tokens_without_visible_content": True,
                "thinking_without_final_answer": True,
            },
        )

    run = run_micro_experiment(
        root=tmp_path,
        suite=suite,
        output_root=tmp_path / "runs",
        model="demo:latest",
        provider="ollama",
        repeat=1,
        timeout=60,
        temperature=0.0,
        invoke=invoke,
    )
    rows = [
        json.loads(line)
        for line in (run.path / "results.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    codes = rows[0]["evaluation"]["failure_codes"]
    report = (run.path / "report.md").read_text(encoding="utf-8")

    assert rows[0]["provider_observation"]["thinking_present"] is True
    assert codes == [
        "EMPTY_VISIBLE_RESPONSE",
        "GENERATED_TOKENS_WITHOUT_VISIBLE_CONTENT",
        "THINKING_WITHOUT_FINAL_ANSWER",
    ]
    assert "Generated tokens but no visible content: 1" in report
    assert "Thinking present without final answer: 1" in report


def test_run_micro_experiment_marks_timeout_errors(tmp_path: Path) -> None:
    suite = ExperimentSuite(
        id="micro-model",
        version="0.1.0",
        name="micro_model_capabilities@0.1.0",
        default_model="demo:latest",
        default_repeat=1,
        warmup_prompt="OK",
        cases=[
            ExperimentCase(
                id="instruction.timeout",
                category="instruction_following",
                prompt="Réponds OK.",
                evaluation={"type": "exact_match", "expected": "OK"},
            )
        ],
        conversation_scenarios=[],
    )

    def timeout_invoke(
        prompt: str,
        history: list[str],
        case: ExperimentCase | None,
    ) -> ProviderResult:
        del prompt, history, case
        return ProviderResult(
            response="",
            model="demo:latest",
            wall_duration_ms=60_000,
            provider_duration_ms=None,
            output_tokens=None,
            tokens_per_second=None,
            error="Timeout Ollama après 60s.",
        )

    run = run_micro_experiment(
        root=tmp_path,
        suite=suite,
        output_root=tmp_path / "runs",
        model="demo:latest",
        provider="ollama",
        repeat=1,
        timeout=60,
        temperature=0.0,
        invoke=timeout_invoke,
    )
    run_dir = run.path

    row = json.loads((run_dir / "results.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert row["evaluation"]["failure_codes"] == ["TIMEOUT"]


def test_run_micro_experiment_marks_provider_errors(tmp_path: Path) -> None:
    suite = ExperimentSuite(
        id="micro-model",
        version="0.1.0",
        name="micro_model_capabilities@0.1.0",
        default_model="demo:latest",
        default_repeat=1,
        warmup_prompt="OK",
        cases=[
            ExperimentCase(
                id="instruction.provider_error",
                category="instruction_following",
                prompt="Réponds OK.",
                evaluation={"type": "exact_match", "expected": "OK"},
            )
        ],
        conversation_scenarios=[],
    )

    def error_invoke(
        prompt: str,
        history: list[str],
        case: ExperimentCase | None,
    ) -> ProviderResult:
        del prompt, history, case
        return ProviderResult(
            response="",
            model="demo:latest",
            wall_duration_ms=10,
            provider_duration_ms=None,
            output_tokens=None,
            tokens_per_second=None,
            error="Impossible de joindre Ollama.",
        )

    run = run_micro_experiment(
        root=tmp_path,
        suite=suite,
        output_root=tmp_path / "runs",
        model="demo:latest",
        provider="ollama",
        repeat=1,
        timeout=60,
        temperature=0.0,
        invoke=error_invoke,
    )
    run_dir = run.path

    row = json.loads((run_dir / "results.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert row["evaluation"]["failure_codes"] == ["PROVIDER_ERROR"]


def test_run_micro_experiment_prints_progress_before_invocation_and_flushes(
    tmp_path: Path,
) -> None:
    suite = ExperimentSuite(
        id="micro-model",
        version="0.1.0",
        name="micro_model_capabilities@0.1.0",
        default_model="demo:latest",
        default_repeat=1,
        warmup_prompt="OK",
        cases=[
            ExperimentCase(
                id="instruction.progress",
                category="instruction_following",
                prompt="Réponds OK.",
                evaluation={"type": "exact_match", "expected": "OK"},
            )
        ],
        conversation_scenarios=[],
    )
    output = RecordingOutput()

    def invoke(prompt: str, history: list[str], case: ExperimentCase | None) -> ProviderResult:
        del prompt, history
        if case is not None:
            assert "[1/1] instruction.progress [run 1/1] ..." in output.getvalue()
            assert output.flush_count > 0
        return ProviderResult("OK", "demo:latest", 5, 4, 1, 100.0)

    run = run_micro_experiment(
        root=tmp_path,
        suite=suite,
        output_root=tmp_path / "runs",
        model="demo:latest",
        provider="ollama",
        repeat=1,
        timeout=10,
        temperature=0.0,
        invoke=invoke,
        output=output,
    )

    text = output.getvalue()
    assert run.status == "completed"
    assert "Probe foundation capabilities experiment" in text
    assert "[warmup] running..." in text
    assert "[warmup] completed in" in text
    assert "[1/1] instruction.progress [run 1/1] PASS" in text
    assert "completed: 1" in text


def test_run_micro_experiment_continues_after_case_timeout(tmp_path: Path) -> None:
    suite = ExperimentSuite(
        id="micro-model",
        version="0.1.0",
        name="micro_model_capabilities@0.1.0",
        default_model="demo:latest",
        default_repeat=1,
        warmup_prompt="OK",
        cases=[
            ExperimentCase(
                id="instruction.timeout",
                category="instruction_following",
                prompt="timeout",
                evaluation={"type": "exact_match", "expected": "OK"},
            ),
            ExperimentCase(
                id="instruction.after_timeout",
                category="instruction_following",
                prompt="ok",
                evaluation={"type": "exact_match", "expected": "OK"},
            ),
        ],
        conversation_scenarios=[],
    )

    def invoke(prompt: str, history: list[str], case: ExperimentCase | None) -> ProviderResult:
        del history, case
        if prompt == "timeout":
            return ProviderResult("", "demo:latest", 10_000, None, None, None, "timeout after 10s")
        return ProviderResult("OK", "demo:latest", 5, 4, 1, 100.0)

    run = run_micro_experiment(
        root=tmp_path,
        suite=suite,
        output_root=tmp_path / "runs",
        model="demo:latest",
        provider="ollama",
        repeat=1,
        timeout=10,
        temperature=0.0,
        invoke=invoke,
    )

    rows = [
        json.loads(line)
        for line in (run.path / "results.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert run.status == "completed"
    assert [row["case_id"] for row in rows] == [
        "instruction.timeout",
        "instruction.after_timeout",
    ]
    assert rows[0]["evaluation"]["status"] == "error"
    assert rows[0]["evaluation"]["failure_codes"] == ["TIMEOUT"]
    assert rows[1]["evaluation"]["status"] == "passed"
    manifest = json.loads((run.path / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "completed"


def test_run_micro_experiment_filters_by_case_and_category(tmp_path: Path) -> None:
    suite = ExperimentSuite(
        id="micro-model",
        version="0.1.0",
        name="micro_model_capabilities@0.1.0",
        default_model="demo:latest",
        default_repeat=1,
        warmup_prompt="OK",
        cases=[
            ExperimentCase(
                id="instruction.one",
                category="instruction_following",
                prompt="one",
                evaluation={"type": "exact_match", "expected": "OK"},
            ),
            ExperimentCase(
                id="json.two",
                category="structured_output",
                prompt="two",
                evaluation={"type": "exact_match", "expected": "OK"},
            ),
        ],
        conversation_scenarios=[],
    )

    def invoke(prompt: str, history: list[str], case: ExperimentCase | None) -> ProviderResult:
        del prompt, history, case
        return ProviderResult("OK", "demo:latest", 5, 4, 1, 100.0)

    case_run = run_micro_experiment(
        root=tmp_path,
        suite=suite,
        output_root=tmp_path / "case-runs",
        model="demo:latest",
        provider="ollama",
        repeat=1,
        timeout=10,
        temperature=0.0,
        invoke=invoke,
        case_ids={"json.two"},
    )
    category_run = run_micro_experiment(
        root=tmp_path,
        suite=suite,
        output_root=tmp_path / "category-runs",
        model="demo:latest",
        provider="ollama",
        repeat=1,
        timeout=10,
        temperature=0.0,
        invoke=invoke,
        categories={"instruction_following"},
    )

    case_rows = [
        json.loads(line)
        for line in (case_run.path / "results.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    category_rows = [
        json.loads(line)
        for line in (category_run.path / "results.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert [row["case_id"] for row in case_rows] == ["json.two"]
    assert [row["case_id"] for row in category_rows] == ["instruction.one"]


def test_run_micro_experiment_handles_keyboard_interrupt_with_partial_results(
    tmp_path: Path,
) -> None:
    suite = ExperimentSuite(
        id="micro-model",
        version="0.1.0",
        name="micro_model_capabilities@0.1.0",
        default_model="demo:latest",
        default_repeat=1,
        warmup_prompt="OK",
        cases=[
            ExperimentCase(
                id="instruction.before_interrupt",
                category="instruction_following",
                prompt="ok",
                evaluation={"type": "exact_match", "expected": "OK"},
            ),
            ExperimentCase(
                id="instruction.interrupt",
                category="instruction_following",
                prompt="interrupt",
                evaluation={"type": "exact_match", "expected": "OK"},
            ),
        ],
        conversation_scenarios=[],
    )
    output = RecordingOutput()

    def invoke(prompt: str, history: list[str], case: ExperimentCase | None) -> ProviderResult:
        del history, case
        if prompt == "interrupt":
            raise KeyboardInterrupt
        return ProviderResult("OK", "demo:latest", 5, 4, 1, 100.0)

    run = run_micro_experiment(
        root=tmp_path,
        suite=suite,
        output_root=tmp_path / "runs",
        model="demo:latest",
        provider="ollama",
        repeat=1,
        timeout=10,
        temperature=0.0,
        invoke=invoke,
        output=output,
    )

    rows = [
        json.loads(line)
        for line in (run.path / "results.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    manifest = json.loads((run.path / "manifest.json").read_text(encoding="utf-8"))
    assert run.status == "interrupted"
    assert manifest["status"] == "interrupted"
    assert manifest["planned_result_count"] == 2
    assert [row["case_id"] for row in rows] == ["instruction.before_interrupt"]
    assert "[probe] experiment interrupted; partial run:" in output.getvalue()
