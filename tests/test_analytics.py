import csv
import json
import sqlite3
from pathlib import Path

from probe_llm_chat.analytics import (
    export_attempts_csv,
    export_csv,
    index_runs,
    write_compare_report,
)


def test_index_runs_imports_completed_runs_idempotently_and_exports_csv(tmp_path: Path) -> None:
    runs = tmp_path / "runs"
    run_dir = write_foundation_run(runs, "foundation--demo--cfg-abc123")
    database = tmp_path / "probe.sqlite"

    first = index_runs(runs, database)
    second = index_runs(runs, database)

    assert first.discovered == 1
    assert first.imported == 1
    assert first.skipped == 0
    assert second.imported == 1
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM attempts").fetchone()[0] == 2
        assert connection.execute("SELECT COUNT(*) FROM failures").fetchone()[0] == 2
        run = connection.execute(
            "SELECT model, closed_output_limit, closed_output_limit_source FROM runs"
        ).fetchone()
        assert run == ("demo:latest", 512, "cli")
        attempt = connection.execute(
            """
            SELECT strict_pass, semantic_pass, protocol_pass, response_path
            FROM attempts
            WHERE case_id = 'instruction.exact_yes'
            """
        ).fetchone()
        assert attempt == (0, 1, 0, "raw/instruction.exact_yes-001.txt")

    output = tmp_path / "attempts.csv"
    exported = export_attempts_csv(database, output)

    assert exported == 2
    rows = list(csv.DictReader(output.open(encoding="utf-8")))
    by_case = {row["case_id"]: row for row in rows}
    assert by_case["instruction.exact_yes"]["run_id"] == run_dir.name
    assert by_case["instruction.exact_yes"]["model"] == "demo:latest"
    assert by_case["instruction.exact_yes"]["failure_codes"] == "FORMAT_VIOLATION|WRONG_ANSWER"
    assert by_case["classification.question_detection"]["failure_codes"] == ""


def test_index_runs_skips_incomplete_or_incompatible_runs(tmp_path: Path) -> None:
    runs = tmp_path / "runs"
    incomplete = runs / "incomplete-run"
    incomplete.mkdir(parents=True)
    (incomplete / "configuration.json").write_text("{}", encoding="utf-8")

    summary = index_runs(runs, tmp_path / "probe.sqlite")

    assert summary.discovered == 1
    assert summary.imported == 0
    assert summary.skipped == 1
    assert "missing manifest.json, results.jsonl" in summary.issues[0]


def test_index_views_surface_unstable_cases_and_shared_failures(tmp_path: Path) -> None:
    runs = tmp_path / "runs"
    write_foundation_run(
        runs,
        "foundation--alpha--cfg-a",
        model="alpha:latest",
        fingerprint="cfg-a",
        rows=[
            result_row(
                case_id="classification.flaky",
                response="OUI",
                failure_codes=[],
                strict_pass=True,
                semantic_pass=True,
                protocol_pass=True,
                repetition=1,
            ),
            result_row(
                case_id="classification.flaky",
                response="NON",
                failure_codes=["WRONG_ANSWER"],
                strict_pass=False,
                semantic_pass=False,
                protocol_pass=True,
                repetition=2,
            ),
            result_row(
                case_id="json.common_failure",
                response="pas du json",
                failure_codes=["INVALID_JSON"],
                strict_pass=False,
                semantic_pass=False,
                protocol_pass=False,
            ),
        ],
    )
    write_foundation_run(
        runs,
        "foundation--beta--cfg-b",
        model="beta:latest",
        fingerprint="cfg-b",
        rows=[
            result_row(
                case_id="json.common_failure",
                response="toujours pas du json",
                failure_codes=["INVALID_JSON"],
                strict_pass=False,
                semantic_pass=False,
                protocol_pass=False,
            )
        ],
    )
    database = tmp_path / "probe.sqlite"

    summary = index_runs(runs, database)

    assert summary.imported == 2
    with sqlite3.connect(database) as connection:
        unstable = connection.execute(
            """
            SELECT model, case_id, repetitions, strict_passes, semantic_passes
            FROM unstable_cases
            """
        ).fetchall()
        assert unstable == [("alpha:latest", "classification.flaky", 2, 1, 1)]
        shared = connection.execute(
            """
            SELECT case_id, failure_code, models, runs, occurrences
            FROM shared_failures
            """
        ).fetchall()
        assert shared == [("json.common_failure", "INVALID_JSON", 2, 2, 2)]
        configs = connection.execute(
            """
            SELECT model, configuration_fingerprint, attempts
            FROM configuration_summary
            ORDER BY model
            """
        ).fetchall()
        assert configs == [("alpha:latest", "cfg-a", 3), ("beta:latest", "cfg-b", 1)]
        case_summary = connection.execute(
            """
            SELECT attempts, failure_codes
            FROM case_model_summary
            WHERE model = 'alpha:latest' AND case_id = 'classification.flaky'
            """
        ).fetchone()
        assert case_summary == (2, 1)

    output = tmp_path / "unstable.csv"
    assert export_csv(database, output, view="unstable-cases") == 1
    rows = list(csv.DictReader(output.open(encoding="utf-8")))
    assert rows[0]["case_id"] == "classification.flaky"


def test_write_compare_report_renders_model_configuration_and_failure_sections(
    tmp_path: Path,
) -> None:
    runs = tmp_path / "runs"
    write_foundation_run(
        runs,
        "foundation--alpha--cfg-a",
        model="alpha:latest",
        fingerprint="cfg-a",
        rows=[
            result_row(
                case_id="classification.diff",
                response="OUI",
                failure_codes=[],
                strict_pass=True,
                semantic_pass=True,
                protocol_pass=True,
            ),
            result_row(
                case_id="json.common_failure",
                response="pas du json",
                failure_codes=["INVALID_JSON"],
                strict_pass=False,
                semantic_pass=False,
                protocol_pass=False,
            ),
        ],
    )
    write_foundation_run(
        runs,
        "foundation--beta--cfg-b",
        model="beta:latest",
        fingerprint="cfg-b",
        rows=[
            result_row(
                case_id="classification.diff",
                response="NON",
                failure_codes=["WRONG_ANSWER"],
                strict_pass=False,
                semantic_pass=False,
                protocol_pass=True,
            ),
            result_row(
                case_id="json.common_failure",
                response="pas du json",
                failure_codes=["INVALID_JSON"],
                strict_pass=False,
                semantic_pass=False,
                protocol_pass=False,
            ),
        ],
    )
    database = tmp_path / "probe.sqlite"
    output = tmp_path / "comparison.md"
    index_runs(runs, database)

    markdown = write_compare_report(database, output, configs=True)

    assert output.read_text(encoding="utf-8") == markdown
    assert "# Probe Comparison Report" in markdown
    assert "## Model Summary" in markdown
    assert "alpha:latest" in markdown
    assert "beta:latest" in markdown
    assert "classification.diff" in markdown
    assert "json.common_failure" in markdown
    assert "INVALID_JSON" in markdown
    assert "cfg-a" in markdown
    assert "Run directories remain authoritative" in markdown


def write_foundation_run(
    runs: Path,
    run_id: str,
    *,
    model: str = "demo:latest",
    fingerprint: str = "abc123",
    rows: list[dict[str, object]] | None = None,
) -> Path:
    run_dir = runs / run_id
    raw_dir = run_dir / "raw"
    raw_dir.mkdir(parents=True)
    run_rows = rows or [
        result_row(
            case_id="instruction.exact_yes",
            response=" Oui.",
            failure_codes=["FORMAT_VIOLATION", "WRONG_ANSWER"],
            strict_pass=False,
            semantic_pass=True,
            protocol_pass=False,
        ),
        result_row(
            case_id="classification.question_detection",
            response="OUI",
            failure_codes=[],
            strict_pass=True,
            semantic_pass=True,
            protocol_pass=True,
        ),
    ]
    configuration = {
        "suite": "micro_model_capabilities@0.1.0",
        "suite_id": "micro-model",
        "suite_public_name": "foundation_capabilities",
        "suite_family": "qualification",
        "suite_legacy_name": "micro_model_capabilities@0.1.0",
        "provider": "ollama",
        "model": model,
        "model_identity": None,
        "repeat": max(int(row["repetition"]) for row in run_rows),
        "timeout_seconds": 60,
        "timeout_semantics": "urllib socket operation timeout per provider invocation",
        "temperature": 0.0,
        "case_filter": None,
        "category_filter": None,
        "conversation_scenarios": "disabled",
        "generation_options": {
            "temperature": 0.0,
            "closed_output_limit": 512,
            "closed_output_limit_source": "cli",
            "closed_output_evaluators": ["exact_match"],
        },
        "started_at": "2026-07-19T10:00:00Z",
        "configuration_fingerprint": fingerprint,
        "run_id": run_id,
    }
    manifest = {
        "kind": "probe-qualification-experiment",
        "status": "completed",
        "configuration": configuration,
        "started_at": "2026-07-19T10:00:00Z",
        "ended_at": "2026-07-19T10:00:02Z",
        "total_wall_duration_ms": 2000,
        "warmup": {
            "wall_duration_ms": 10,
            "provider_duration_ms": 9,
            "provider_error": None,
            "response": "OK",
        },
        "result_count": len(run_rows),
        "planned_result_count": len(run_rows),
        "artifacts": ["configuration.json", "manifest.json", "results.jsonl", "raw/"],
    }
    (run_dir / "configuration.json").write_text(
        json.dumps(configuration, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (run_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    with (run_dir / "results.jsonl").open("w", encoding="utf-8") as handle:
        for row in run_rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            (raw_dir / Path(row["raw_path"]).name).write_text(
                row["raw_response"],
                encoding="utf-8",
            )
    return run_dir


def result_row(
    *,
    case_id: str,
    response: str,
    failure_codes: list[str],
    strict_pass: bool,
    semantic_pass: bool,
    protocol_pass: bool,
    repetition: int = 1,
) -> dict[str, object]:
    status = "passed" if strict_pass else "failed"
    return {
        "suite": "micro_model_capabilities@0.1.0",
        "suite_id": "micro-model",
        "suite_public_name": "foundation_capabilities",
        "suite_family": "qualification",
        "case_id": case_id,
        "category": case_id.split(".")[0],
        "level": 1,
        "repetition": repetition,
        "provider": "ollama",
        "model": "demo:latest",
        "prompt": "prompt",
        "response": response,
        "raw_response": response,
        "normalized_response": response.strip(),
        "started_at": "2026-07-19T10:00:00Z",
        "ended_at": "2026-07-19T10:00:01Z",
        "wall_duration_ms": 1000,
        "provider_duration_ms": 990,
        "input_tokens": None,
        "output_tokens": 4,
        "tokens_per_second": 4.0,
        "provider_observation": {
            "api": "ollama.generate",
            "done": True,
            "done_reason": "stop",
            "content_present": True,
            "thinking_present": False,
            "generated_tokens": 4,
            "prompt_tokens": 10,
            "generated_tokens_without_visible_content": False,
            "thinking_without_final_answer": False,
        },
        "response_size_bytes": len(response.encode("utf-8")),
        "retries": 0,
        "raw_path": f"raw/{case_id}-{repetition:03d}.txt",
        "error": None,
        "evaluation": {
            "status": status,
            "evaluator": "exact_match",
            "expected": "OUI",
            "observed": response,
            "normalized_response": response.strip(),
            "failure_codes": failure_codes,
            "strict_pass": strict_pass,
            "normalized_pass": strict_pass,
            "semantic_pass": semantic_pass,
            "protocol_pass": protocol_pass,
            "manual_review": False,
        },
    }
