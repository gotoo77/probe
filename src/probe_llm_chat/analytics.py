from __future__ import annotations

import csv
import hashlib
import json
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1

EXPORT_VIEWS = {
    "attempts": "export_attempts",
    "run-summary": "run_pass_summary",
    "case-summary": "case_model_summary",
    "unstable-cases": "unstable_cases",
    "shared-failures": "shared_failures",
    "provider-distribution": "provider_token_distribution",
    "configuration-summary": "configuration_summary",
}


@dataclass(frozen=True, slots=True)
class IndexSummary:
    discovered: int = 0
    imported: int = 0
    skipped: int = 0
    issues: list[str] = field(default_factory=list)


def index_runs(runs_root: Path, database_path: Path) -> IndexSummary:
    runs_root = runs_root.expanduser().resolve()
    database_path = database_path.expanduser().resolve()
    database_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(database_path) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        initialize_schema(connection)
        discovered = imported = skipped = 0
        issues: list[str] = []
        for run_dir in discover_run_dirs(runs_root):
            discovered += 1
            result = import_run(connection, run_dir)
            if result is None:
                imported += 1
            else:
                skipped += 1
                issues.append(result)
        connection.commit()
    return IndexSummary(
        discovered=discovered,
        imported=imported,
        skipped=skipped,
        issues=issues,
    )


def export_csv(database_path: Path, output_path: Path, view: str = "attempts") -> int:
    table_or_view = EXPORT_VIEWS.get(view)
    if table_or_view is None:
        supported = ", ".join(sorted(EXPORT_VIEWS))
        raise RuntimeError(f"Unknown export view {view!r}. Supported views: {supported}.")
    database_path = database_path.expanduser().resolve()
    output_path = output_path.expanduser().resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(database_path) as connection:
        initialize_schema(connection)
        connection.row_factory = sqlite3.Row
        rows = connection.execute(f"SELECT * FROM {table_or_view}").fetchall()
    fieldnames = list(rows[0].keys()) if rows else default_csv_fields(view)
    with output_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(dict(row) for row in rows)
    return len(rows)


def export_attempts_csv(database_path: Path, output_path: Path) -> int:
    return export_csv(database_path, output_path, view="attempts")


def write_compare_report(
    database_path: Path,
    output_path: Path | None = None,
    *,
    model: str | None = None,
    configs: bool = False,
) -> str:
    markdown = render_compare_report(database_path, model=model, configs=configs)
    if output_path is not None:
        output_path = output_path.expanduser().resolve()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(markdown, encoding="utf-8")
    return markdown


def render_compare_report(
    database_path: Path,
    *,
    model: str | None = None,
    configs: bool = False,
) -> str:
    database_path = database_path.expanduser().resolve()
    with sqlite3.connect(database_path) as connection:
        initialize_schema(connection)
        connection.row_factory = sqlite3.Row
        model_filter = "WHERE model = ?" if model else ""
        model_params: tuple[str, ...] = (model,) if model else ()
        run_summary = connection.execute(
            f"""
            SELECT
                model,
                COUNT(DISTINCT run_id) AS runs,
                SUM(attempts) AS attempts,
                SUM(strict_passes) AS strict_passes,
                SUM(semantic_passes) AS semantic_passes,
                SUM(protocol_passes) AS protocol_passes
            FROM run_pass_summary
            {model_filter}
            GROUP BY model
            ORDER BY model
            """,
            model_params,
        ).fetchall()
        config_summary = connection.execute(
            f"""
            SELECT
                model,
                configuration_fingerprint,
                closed_output_limit,
                closed_output_limit_source,
                runs,
                attempts,
                strict_passes,
                semantic_passes,
                protocol_passes
            FROM configuration_summary
            {model_filter}
            ORDER BY model, configuration_fingerprint
            """,
            model_params,
        ).fetchall()
        distinguishing_cases = connection.execute(
            f"""
            WITH rates AS (
                SELECT
                    model,
                    case_id,
                    category,
                    SUM(strict_passes) AS strict_passes,
                    SUM(attempts) AS attempts,
                    1.0 * SUM(strict_passes) / SUM(attempts) AS strict_rate
                FROM case_model_summary
                {model_filter}
                GROUP BY model, case_id, category
            ),
            spread AS (
                SELECT
                    case_id,
                    category,
                    MIN(strict_rate) AS min_strict_rate,
                    MAX(strict_rate) AS max_strict_rate,
                    COUNT(DISTINCT model) AS models
                FROM rates
                GROUP BY case_id, category
            )
            SELECT
                case_id,
                category,
                ROUND(min_strict_rate * 100, 1) AS min_strict_pct,
                ROUND(max_strict_rate * 100, 1) AS max_strict_pct,
                ROUND((max_strict_rate - min_strict_rate) * 100, 1) AS spread_pct
            FROM spread
            WHERE models > 1 AND min_strict_rate <> max_strict_rate
            ORDER BY spread_pct DESC, case_id
            LIMIT 20
            """,
            model_params,
        ).fetchall()
        case_details = fetch_case_details(connection, distinguishing_cases, model)
        shared_failures = connection.execute(
            """
            SELECT case_id, category, failure_code, models, runs, occurrences
            FROM shared_failures
            ORDER BY models DESC, occurrences DESC, case_id, failure_code
            LIMIT 20
            """
        ).fetchall()
        unstable = connection.execute(
            f"""
            SELECT
                model,
                configuration_fingerprint,
                case_id,
                category,
                repetitions,
                strict_passes,
                semantic_passes,
                protocol_passes
            FROM unstable_cases
            {model_filter}
            ORDER BY model, case_id
            LIMIT 20
            """,
            model_params,
        ).fetchall()
        provider = connection.execute(
            f"""
            SELECT
                model,
                done_reason,
                thinking_present,
                generated_tokens_without_visible_content,
                thinking_without_final_answer,
                SUM(attempts) AS attempts
            FROM provider_token_distribution
            {model_filter}
            GROUP BY
                model,
                done_reason,
                thinking_present,
                generated_tokens_without_visible_content,
                thinking_without_final_answer
            ORDER BY attempts DESC, model, done_reason
            LIMIT 20
            """,
            model_params,
        ).fetchall()
        runs = connection.execute(
            f"""
            SELECT
                run_id,
                model,
                started_at,
                configuration_fingerprint,
                run_path
            FROM runs
            {model_filter}
            ORDER BY started_at, run_id
            """,
            model_params,
        ).fetchall()

    lines = [
        "# Probe Comparison Report",
        "",
        "This report is derived from `probe.sqlite`. Run directories remain authoritative.",
        "",
        "## Scope",
        "",
        f"- Database: `{database_path}`",
        f"- Model filter: `{model}`" if model else "- Model filter: none",
        f"- Runs: {len(runs)}",
        f"- Models: {len({row['model'] for row in runs})}",
        "",
        "## Model Summary",
        "",
    ]
    lines.extend(markdown_table(run_summary, rate_columns=True))
    lines.extend(["", "## Configuration Summary", ""])
    if configs or model:
        lines.extend(markdown_table(config_summary, rate_columns=True))
    else:
        lines.append(
            "Use `probe compare --configs` to include per-configuration detail in this section."
        )
    lines.extend(["", "## Distinguishing Cases", ""])
    lines.extend(markdown_table(distinguishing_cases))
    if case_details:
        lines.extend(["", "## Distinguishing Case Details", ""])
        lines.extend(markdown_table(case_details, rate_columns=True))
    lines.extend(["", "## Shared Failures", ""])
    lines.extend(markdown_table(shared_failures))
    lines.extend(["", "## Unstable Cases", ""])
    lines.extend(markdown_table(unstable))
    lines.extend(["", "## Provider Diagnostics", ""])
    lines.extend(markdown_table(provider))
    lines.extend(["", "## Source Runs", ""])
    lines.extend(markdown_table(runs))
    lines.extend(["", "## Limits", ""])
    lines.extend(
        [
            "- This report compares indexed observations, not model quality in general.",
            "- Empty sections mean no indexed rows matched the corresponding query.",
            "- Raw responses are referenced through the indexed run paths and response paths.",
        ]
    )
    return "\n".join(lines) + "\n"


def fetch_case_details(
    connection: sqlite3.Connection,
    cases: list[sqlite3.Row],
    model: str | None,
) -> list[sqlite3.Row]:
    if not cases:
        return []
    case_ids = [str(row["case_id"]) for row in cases[:10]]
    placeholders = sql_placeholders(len(case_ids))
    params: list[str] = case_ids
    model_clause = ""
    if model:
        model_clause = "AND model = ?"
        params.append(model)
    return connection.execute(
        f"""
        SELECT
            model,
            configuration_fingerprint,
            case_id,
            category,
            attempts,
            strict_passes,
            semantic_passes,
            protocol_passes
        FROM case_model_summary
        WHERE case_id IN ({placeholders}) {model_clause}
        ORDER BY case_id, model, configuration_fingerprint
        """,
        tuple(params),
    ).fetchall()


def markdown_table(rows: list[sqlite3.Row], *, rate_columns: bool = False) -> list[str]:
    if not rows:
        return ["No rows."]
    records = [dict(row) for row in rows]
    if rate_columns:
        for record in records:
            attempts = record.get("attempts")
            if isinstance(attempts, int) and attempts > 0:
                for key in ("strict_passes", "semantic_passes", "protocol_passes"):
                    if key in record:
                        label = key.replace("_passes", "_rate")
                        record[label] = f"{float(record[key]) / attempts * 100:.1f}%"
    headers = list(records[0].keys())
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for record in records:
        lines.append(
            "| " + " | ".join(markdown_cell(record.get(header)) for header in headers) + " |"
        )
    return lines


def markdown_cell(value: object) -> str:
    if value is None:
        return ""
    text = str(value)
    return text.replace("|", "\\|").replace("\n", " ")


def discover_run_dirs(runs_root: Path) -> list[Path]:
    if not runs_root.exists():
        return []
    return sorted(path for path in runs_root.iterdir() if path.is_dir())


def initialize_schema(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS schema_meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS runs (
            run_id TEXT PRIMARY KEY,
            run_path TEXT NOT NULL,
            started_at TEXT,
            ended_at TEXT,
            status TEXT NOT NULL,
            suite TEXT NOT NULL,
            suite_id TEXT,
            suite_public_name TEXT,
            suite_family TEXT,
            suite_legacy_name TEXT,
            provider TEXT NOT NULL,
            model TEXT NOT NULL,
            model_identity_json TEXT,
            repeat_count INTEGER,
            timeout_seconds INTEGER,
            timeout_semantics TEXT,
            temperature REAL,
            case_filter_json TEXT,
            category_filter_json TEXT,
            conversation_scenarios TEXT,
            generation_options_json TEXT,
            closed_output_limit INTEGER,
            closed_output_limit_source TEXT,
            configuration_fingerprint TEXT,
            result_count INTEGER,
            planned_result_count INTEGER,
            total_wall_duration_ms INTEGER,
            configuration_sha256 TEXT NOT NULL,
            manifest_sha256 TEXT NOT NULL,
            results_sha256 TEXT NOT NULL,
            source_hash TEXT NOT NULL,
            indexed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS attempts (
            attempt_id TEXT PRIMARY KEY,
            run_id TEXT NOT NULL REFERENCES runs(run_id) ON DELETE CASCADE,
            case_id TEXT NOT NULL,
            category TEXT,
            level INTEGER,
            repetition INTEGER NOT NULL,
            evaluator TEXT,
            status TEXT,
            expected_json TEXT,
            strict_pass INTEGER NOT NULL,
            normalized_pass INTEGER NOT NULL,
            semantic_pass INTEGER NOT NULL,
            protocol_pass INTEGER NOT NULL,
            manual_review INTEGER NOT NULL,
            started_at TEXT,
            ended_at TEXT,
            wall_duration_ms INTEGER,
            provider_duration_ms INTEGER,
            input_tokens INTEGER,
            output_tokens INTEGER,
            tokens_per_second REAL,
            provider_observation_json TEXT,
            done_reason TEXT,
            generated_tokens INTEGER,
            prompt_tokens INTEGER,
            content_present INTEGER,
            thinking_present INTEGER,
            generated_tokens_without_visible_content INTEGER,
            thinking_without_final_answer INTEGER,
            response_size_bytes INTEGER,
            response_path TEXT,
            raw_response_sha256 TEXT,
            error TEXT,
            UNIQUE(run_id, case_id, repetition)
        );

        CREATE TABLE IF NOT EXISTS failures (
            attempt_id TEXT NOT NULL REFERENCES attempts(attempt_id) ON DELETE CASCADE,
            failure_index INTEGER NOT NULL,
            failure_code TEXT NOT NULL,
            PRIMARY KEY (attempt_id, failure_index)
        );

        CREATE INDEX IF NOT EXISTS idx_attempts_run_model_case
            ON attempts(run_id, case_id, repetition);
        CREATE INDEX IF NOT EXISTS idx_attempts_case
            ON attempts(case_id);
        CREATE INDEX IF NOT EXISTS idx_failures_code
            ON failures(failure_code);

        DROP VIEW IF EXISTS export_attempts;
        DROP VIEW IF EXISTS run_pass_summary;
        DROP VIEW IF EXISTS case_model_summary;
        DROP VIEW IF EXISTS unstable_cases;
        DROP VIEW IF EXISTS shared_failures;
        DROP VIEW IF EXISTS provider_token_distribution;
        DROP VIEW IF EXISTS configuration_summary;

        CREATE VIEW export_attempts AS
        SELECT
            runs.run_id,
            runs.run_path,
            runs.started_at AS run_started_at,
            runs.ended_at AS run_ended_at,
            runs.status AS run_status,
            runs.suite,
            runs.suite_id,
            runs.suite_public_name,
            runs.suite_family,
            runs.provider,
            runs.model,
            runs.temperature,
            runs.repeat_count,
            runs.timeout_seconds,
            runs.closed_output_limit,
            runs.closed_output_limit_source,
            runs.configuration_fingerprint,
            attempts.attempt_id,
            attempts.case_id,
            attempts.category,
            attempts.level,
            attempts.repetition,
            attempts.evaluator,
            attempts.status,
            attempts.strict_pass,
            attempts.normalized_pass,
            attempts.semantic_pass,
            attempts.protocol_pass,
            attempts.manual_review,
            attempts.started_at AS attempt_started_at,
            attempts.ended_at AS attempt_ended_at,
            attempts.wall_duration_ms,
            attempts.provider_duration_ms,
            attempts.input_tokens,
            attempts.output_tokens,
            attempts.tokens_per_second,
            attempts.done_reason,
            attempts.generated_tokens,
            attempts.prompt_tokens,
            attempts.content_present,
            attempts.thinking_present,
            attempts.generated_tokens_without_visible_content,
            attempts.thinking_without_final_answer,
            attempts.response_size_bytes,
            attempts.response_path,
            attempts.raw_response_sha256,
            attempts.error,
            (
                SELECT GROUP_CONCAT(ordered_failures.failure_code, '|')
                FROM (
                    SELECT failure_code
                    FROM failures
                    WHERE failures.attempt_id = attempts.attempt_id
                    ORDER BY failure_index
                ) AS ordered_failures
            ) AS failure_codes
        FROM attempts
        JOIN runs ON runs.run_id = attempts.run_id
        ORDER BY runs.started_at, runs.run_id, attempts.case_id, attempts.repetition;

        CREATE VIEW run_pass_summary AS
        SELECT
            runs.run_id,
            runs.run_path,
            runs.started_at,
            runs.ended_at,
            runs.status,
            runs.suite,
            runs.suite_public_name,
            runs.provider,
            runs.model,
            runs.temperature,
            runs.repeat_count,
            runs.closed_output_limit,
            runs.closed_output_limit_source,
            runs.configuration_fingerprint,
            SUM(attempts.strict_pass) AS strict_passes,
            SUM(attempts.semantic_pass) AS semantic_passes,
            SUM(attempts.protocol_pass) AS protocol_passes,
            COUNT(*) AS attempts
        FROM runs
        JOIN attempts ON attempts.run_id = runs.run_id
        GROUP BY runs.run_id
        ORDER BY runs.started_at, runs.run_id;

        CREATE VIEW case_model_summary AS
        SELECT
            runs.model,
            runs.configuration_fingerprint,
            attempts.case_id,
            attempts.category,
            attempts.evaluator,
            COUNT(DISTINCT runs.run_id) AS runs,
            COUNT(*) AS attempts,
            SUM(attempts.strict_pass) AS strict_passes,
            SUM(attempts.semantic_pass) AS semantic_passes,
            SUM(attempts.protocol_pass) AS protocol_passes,
            (
                SELECT COUNT(*)
                FROM failures
                JOIN attempts AS failure_attempts
                    ON failure_attempts.attempt_id = failures.attempt_id
                JOIN runs AS failure_runs
                    ON failure_runs.run_id = failure_attempts.run_id
                WHERE
                    failure_runs.model = runs.model
                    AND failure_runs.configuration_fingerprint IS runs.configuration_fingerprint
                    AND failure_attempts.case_id = attempts.case_id
            ) AS failure_codes
        FROM attempts
        JOIN runs ON runs.run_id = attempts.run_id
        GROUP BY
            runs.model,
            runs.configuration_fingerprint,
            attempts.case_id,
            attempts.category,
            attempts.evaluator
        ORDER BY attempts.case_id, runs.model, runs.configuration_fingerprint;

        CREATE VIEW unstable_cases AS
        SELECT
            runs.run_id,
            runs.model,
            runs.configuration_fingerprint,
            attempts.case_id,
            attempts.category,
            COUNT(*) AS repetitions,
            SUM(attempts.strict_pass) AS strict_passes,
            SUM(attempts.semantic_pass) AS semantic_passes,
            SUM(attempts.protocol_pass) AS protocol_passes
        FROM attempts
        JOIN runs ON runs.run_id = attempts.run_id
        GROUP BY runs.run_id, attempts.case_id
        HAVING
            COUNT(*) > 1
            AND (
                MIN(attempts.strict_pass) <> MAX(attempts.strict_pass)
                OR MIN(attempts.semantic_pass) <> MAX(attempts.semantic_pass)
                OR MIN(attempts.protocol_pass) <> MAX(attempts.protocol_pass)
            )
        ORDER BY runs.model, attempts.case_id;

        CREATE VIEW shared_failures AS
        SELECT
            attempts.case_id,
            attempts.category,
            failures.failure_code,
            COUNT(DISTINCT runs.model) AS models,
            COUNT(DISTINCT runs.run_id) AS runs,
            COUNT(*) AS occurrences
        FROM failures
        JOIN attempts ON attempts.attempt_id = failures.attempt_id
        JOIN runs ON runs.run_id = attempts.run_id
        GROUP BY attempts.case_id, attempts.category, failures.failure_code
        HAVING COUNT(DISTINCT runs.model) > 1
        ORDER BY models DESC, occurrences DESC, attempts.case_id, failures.failure_code;

        CREATE VIEW provider_token_distribution AS
        SELECT
            runs.model,
            runs.configuration_fingerprint,
            attempts.done_reason,
            attempts.generated_tokens,
            attempts.output_tokens,
            attempts.thinking_present,
            attempts.generated_tokens_without_visible_content,
            attempts.thinking_without_final_answer,
            COUNT(*) AS attempts
        FROM attempts
        JOIN runs ON runs.run_id = attempts.run_id
        GROUP BY
            runs.model,
            runs.configuration_fingerprint,
            attempts.done_reason,
            attempts.generated_tokens,
            attempts.output_tokens,
            attempts.thinking_present,
            attempts.generated_tokens_without_visible_content,
            attempts.thinking_without_final_answer
        ORDER BY runs.model, attempts.done_reason, attempts.generated_tokens;

        CREATE VIEW configuration_summary AS
        SELECT
            runs.model,
            runs.configuration_fingerprint,
            runs.temperature,
            runs.repeat_count,
            runs.timeout_seconds,
            runs.closed_output_limit,
            runs.closed_output_limit_source,
            COUNT(DISTINCT runs.run_id) AS runs,
            COUNT(attempts.attempt_id) AS attempts,
            SUM(attempts.strict_pass) AS strict_passes,
            SUM(attempts.semantic_pass) AS semantic_passes,
            SUM(attempts.protocol_pass) AS protocol_passes
        FROM runs
        LEFT JOIN attempts ON attempts.run_id = runs.run_id
        GROUP BY
            runs.model,
            runs.configuration_fingerprint,
            runs.temperature,
            runs.repeat_count,
            runs.timeout_seconds,
            runs.closed_output_limit,
            runs.closed_output_limit_source
        ORDER BY runs.model, runs.configuration_fingerprint;
        """
    )
    version = connection.execute(
        "SELECT value FROM schema_meta WHERE key = 'schema_version'"
    ).fetchone()
    if version is None:
        connection.execute(
            "INSERT INTO schema_meta (key, value) VALUES ('schema_version', ?)",
            (str(SCHEMA_VERSION),),
        )
    elif int(version[0]) != SCHEMA_VERSION:
        raise RuntimeError(
            f"Unsupported analytical index schema version {version[0]} "
            f"(expected {SCHEMA_VERSION}). Rebuild the index."
        )


def import_run(connection: sqlite3.Connection, run_dir: Path) -> str | None:
    required = {
        "configuration.json": run_dir / "configuration.json",
        "manifest.json": run_dir / "manifest.json",
        "results.jsonl": run_dir / "results.jsonl",
    }
    missing = [name for name, path in required.items() if not path.is_file()]
    if missing:
        return f"{run_dir}: missing {', '.join(missing)}"

    try:
        configuration = read_json(required["configuration.json"])
        manifest = read_json(required["manifest.json"])
        rows = read_jsonl(required["results.jsonl"])
    except (OSError, json.JSONDecodeError) as exc:
        return f"{run_dir}: invalid JSON artifact ({exc})"

    run_id = str(configuration.get("run_id") or "")
    if not run_id:
        return f"{run_dir}: configuration.json has no run_id"
    if manifest.get("status") != "completed":
        return f"{run_dir}: run status is {manifest.get('status')!r}"
    if manifest.get("result_count") != manifest.get("planned_result_count"):
        return f"{run_dir}: incomplete result count"
    if len(rows) != manifest.get("result_count"):
        return f"{run_dir}: results.jsonl row count does not match manifest"
    if configuration.get("run_id") != manifest.get("configuration", {}).get("run_id"):
        return f"{run_dir}: manifest configuration does not match configuration.json"

    generation_options = configuration.get("generation_options") or {}
    hashes = {
        "configuration_sha256": sha256_file(required["configuration.json"]),
        "manifest_sha256": sha256_file(required["manifest.json"]),
        "results_sha256": sha256_file(required["results.jsonl"]),
    }
    source_hash = sha256_text("|".join(hashes.values()))

    connection.execute("DELETE FROM runs WHERE run_id = ?", (run_id,))
    connection.execute(
        f"""
        INSERT INTO runs (
            run_id, run_path, started_at, ended_at, status, suite, suite_id,
            suite_public_name, suite_family, suite_legacy_name, provider, model,
            model_identity_json, repeat_count, timeout_seconds, timeout_semantics,
            temperature, case_filter_json, category_filter_json, conversation_scenarios,
            generation_options_json, closed_output_limit, closed_output_limit_source,
            configuration_fingerprint, result_count, planned_result_count,
            total_wall_duration_ms, configuration_sha256, manifest_sha256,
            results_sha256, source_hash
        ) VALUES ({sql_placeholders(31)})
        """,
        (
            run_id,
            str(run_dir),
            manifest.get("started_at") or configuration.get("started_at"),
            manifest.get("ended_at"),
            str(manifest.get("status")),
            str(configuration.get("suite")),
            configuration.get("suite_id"),
            configuration.get("suite_public_name"),
            configuration.get("suite_family"),
            configuration.get("suite_legacy_name"),
            str(configuration.get("provider")),
            str(configuration.get("model")),
            json_dumps(configuration.get("model_identity")),
            configuration.get("repeat"),
            configuration.get("timeout_seconds"),
            configuration.get("timeout_semantics"),
            configuration.get("temperature"),
            json_dumps(configuration.get("case_filter")),
            json_dumps(configuration.get("category_filter")),
            configuration.get("conversation_scenarios"),
            json_dumps(generation_options),
            generation_options.get("closed_output_limit"),
            generation_options.get("closed_output_limit_source"),
            configuration.get("configuration_fingerprint"),
            manifest.get("result_count"),
            manifest.get("planned_result_count"),
            manifest.get("total_wall_duration_ms"),
            hashes["configuration_sha256"],
            hashes["manifest_sha256"],
            hashes["results_sha256"],
            source_hash,
        ),
    )
    for row in rows:
        import_attempt(connection, run_id, run_dir, row)
    return None


def import_attempt(
    connection: sqlite3.Connection,
    run_id: str,
    run_dir: Path,
    row: dict[str, Any],
) -> None:
    case_id = str(row.get("case_id"))
    repetition_value = row.get("repetition")
    if repetition_value is None:
        raise RuntimeError(f"{run_id}: row for {case_id} has no repetition")
    repetition = int(repetition_value)
    attempt_id = f"{run_id}:{case_id}:{repetition}"
    evaluation = row.get("evaluation") or {}
    observation = row.get("provider_observation") or {}
    raw_path = row.get("raw_path")
    raw_response = row.get("raw_response") or row.get("response") or ""
    raw_hash = response_hash(run_dir, raw_path, str(raw_response))
    connection.execute(
        f"""
        INSERT INTO attempts (
            attempt_id, run_id, case_id, category, level, repetition, evaluator,
            status, expected_json, strict_pass, normalized_pass, semantic_pass,
            protocol_pass, manual_review, started_at, ended_at,
            wall_duration_ms, provider_duration_ms, input_tokens, output_tokens,
            tokens_per_second, provider_observation_json, done_reason,
            generated_tokens, prompt_tokens, content_present, thinking_present,
            generated_tokens_without_visible_content, thinking_without_final_answer,
            response_size_bytes, response_path, raw_response_sha256, error
        ) VALUES ({sql_placeholders(33)})
        """,
        (
            attempt_id,
            run_id,
            case_id,
            row.get("category"),
            row.get("level"),
            repetition,
            evaluation.get("evaluator"),
            evaluation.get("status"),
            json_dumps(evaluation.get("expected")),
            int(bool(evaluation.get("strict_pass"))),
            int(bool(evaluation.get("normalized_pass"))),
            int(bool(evaluation.get("semantic_pass"))),
            int(bool(evaluation.get("protocol_pass"))),
            int(bool(evaluation.get("manual_review"))),
            row.get("started_at"),
            row.get("ended_at"),
            row.get("wall_duration_ms"),
            row.get("provider_duration_ms"),
            row.get("input_tokens"),
            row.get("output_tokens"),
            row.get("tokens_per_second"),
            json_dumps(observation),
            observation.get("done_reason"),
            observation.get("generated_tokens"),
            observation.get("prompt_tokens"),
            bool_to_int(observation.get("content_present")),
            bool_to_int(observation.get("thinking_present")),
            bool_to_int(observation.get("generated_tokens_without_visible_content")),
            bool_to_int(observation.get("thinking_without_final_answer")),
            row.get("response_size_bytes"),
            raw_path,
            raw_hash,
            row.get("error"),
        ),
    )
    for index, code in enumerate(evaluation.get("failure_codes") or []):
        connection.execute(
            """
            INSERT INTO failures (attempt_id, failure_index, failure_code)
            VALUES (?, ?, ?)
            """,
            (attempt_id, index, str(code)),
        )


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise json.JSONDecodeError("expected JSON object", "", 0)
    return value


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        value = json.loads(line)
        if not isinstance(value, dict):
            raise json.JSONDecodeError("expected JSON object per line", line, 0)
        rows.append(value)
    return rows


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def response_hash(run_dir: Path, raw_path: object, fallback: str) -> str:
    if isinstance(raw_path, str):
        path = run_dir / raw_path
        if path.is_file():
            return sha256_file(path)
    return sha256_text(fallback)


def json_dumps(value: Any) -> str | None:
    if value is None:
        return None
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def bool_to_int(value: object) -> int | None:
    if value is None:
        return None
    return int(bool(value))


def default_csv_fields(view: str) -> list[str]:
    fields = DEFAULT_CSV_FIELDS.get(view)
    if fields is None:
        raise RuntimeError(f"No CSV field definition for export view {view!r}.")
    return fields


DEFAULT_CSV_FIELDS = {
    "attempts": [
        "run_id",
        "run_path",
        "run_started_at",
        "run_ended_at",
        "run_status",
        "suite",
        "suite_id",
        "suite_public_name",
        "suite_family",
        "provider",
        "model",
        "temperature",
        "repeat_count",
        "timeout_seconds",
        "closed_output_limit",
        "closed_output_limit_source",
        "configuration_fingerprint",
        "attempt_id",
        "case_id",
        "category",
        "level",
        "repetition",
        "evaluator",
        "status",
        "strict_pass",
        "normalized_pass",
        "semantic_pass",
        "protocol_pass",
        "manual_review",
        "attempt_started_at",
        "attempt_ended_at",
        "wall_duration_ms",
        "provider_duration_ms",
        "input_tokens",
        "output_tokens",
        "tokens_per_second",
        "done_reason",
        "generated_tokens",
        "prompt_tokens",
        "content_present",
        "thinking_present",
        "generated_tokens_without_visible_content",
        "thinking_without_final_answer",
        "response_size_bytes",
        "response_path",
        "raw_response_sha256",
        "error",
        "failure_codes",
    ],
    "run-summary": [
        "run_id",
        "run_path",
        "started_at",
        "ended_at",
        "status",
        "suite",
        "suite_public_name",
        "provider",
        "model",
        "temperature",
        "repeat_count",
        "closed_output_limit",
        "closed_output_limit_source",
        "configuration_fingerprint",
        "strict_passes",
        "semantic_passes",
        "protocol_passes",
        "attempts",
    ],
    "case-summary": [
        "model",
        "configuration_fingerprint",
        "case_id",
        "category",
        "evaluator",
        "runs",
        "attempts",
        "strict_passes",
        "semantic_passes",
        "protocol_passes",
        "failure_codes",
    ],
    "unstable-cases": [
        "run_id",
        "model",
        "configuration_fingerprint",
        "case_id",
        "category",
        "repetitions",
        "strict_passes",
        "semantic_passes",
        "protocol_passes",
    ],
    "shared-failures": [
        "case_id",
        "category",
        "failure_code",
        "models",
        "runs",
        "occurrences",
    ],
    "provider-distribution": [
        "model",
        "configuration_fingerprint",
        "done_reason",
        "generated_tokens",
        "output_tokens",
        "thinking_present",
        "generated_tokens_without_visible_content",
        "thinking_without_final_answer",
        "attempts",
    ],
    "configuration-summary": [
        "model",
        "configuration_fingerprint",
        "temperature",
        "repeat_count",
        "timeout_seconds",
        "closed_output_limit",
        "closed_output_limit_source",
        "runs",
        "attempts",
        "strict_passes",
        "semantic_passes",
        "protocol_passes",
    ],
}


def sql_placeholders(count: int) -> str:
    return ", ".join("?" for _ in range(count))
