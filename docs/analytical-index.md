# Probe Analytical Index

## Decision

Probe keeps run artifacts as the durable experimental evidence. The analytical
SQLite database is a reconstructible projection built from completed run
directories. It can be deleted and rebuilt without losing evidence.

The first supported projection targets Foundation Capabilities Suite runs that
contain:

- `configuration.json`
- `manifest.json`
- `results.jsonl`
- `raw/`

`report.md` is derived documentation for humans. It is not imported as
authoritative analytical data.

## Confirmed Friction

Foundation runs already contain structured data, but cross-run questions are
awkward with separate JSONL files:

- aggregate strict, semantic and protocol pass counts by model;
- compare cases across models;
- find cases unstable across repetitions;
- count failure codes when one attempt has multiple codes;
- compare `closed_output_limit` and `closed_output_limit_source`;
- inspect provider observations such as `done_reason`, generated tokens and
  thinking diagnostics.

CSV alone can answer simple aggregations, but it flattens repeated failure codes
and nested provider observations. Writing CSV or SQLite during execution would
duplicate runtime persistence and risk divergence from the run artifacts.

## Architecture

```text
runs on disk
        |
        v
read and validate completed runs
        |
        v
probe.sqlite
        |
        v
queries and CSV exports
```

The indexer never modifies run directories. Reindexing a run deletes and
recreates that run's rows in SQLite, so repeated imports are idempotent.

## Schema

`runs` stores one row per completed run:

- run identity, path, status and timestamps;
- suite identity and public name;
- provider, model and model identity JSON;
- repeat count, timeout, temperature and generation options JSON;
- `closed_output_limit` and `closed_output_limit_source`;
- configuration fingerprint;
- result counts and duration;
- SHA-256 hashes for `configuration.json`, `manifest.json`, `results.jsonl`,
  plus a combined source hash.

`attempts` stores one row per run/case/repetition:

- stable `attempt_id = run_id:case_id:repetition`;
- case id, category, level and evaluator;
- strict, normalized, semantic and protocol pass flags;
- manual review flag;
- timings, token counts and response size;
- selected provider observation fields and full provider observation JSON;
- raw response path and raw response hash;
- provider error if any.

`failures` stores zero or more failure codes per attempt.

The response text is not copied into SQLite in tranche 1. The index stores the
relative raw response path and a hash instead. This keeps the database compact
while preserving traceability to the source artifact.

## Commands

Build or rebuild the projection:

```bash
probe index runs --database probe.sqlite
```

Export the attempt-level view:

```bash
probe export csv --database probe.sqlite --output foundation-attempts.csv
```

Export a predefined analytical view:

```bash
probe export csv \
  --database probe.sqlite \
  --view unstable-cases \
  --output unstable-cases.csv
```

Produce a Markdown comparison report:

```bash
probe compare --database probe.sqlite --output comparison.md
probe compare --database probe.sqlite --model qwen3:4b --configs --output qwen-configs.md
```

The CSV uses one row per attempt. Multiple failure codes are joined with `|`.
Raw response text is not exported by default; `response_path` and
`raw_response_sha256` are exported.

Supported CSV views:

- `attempts`: one row per run/case/repetition attempt;
- `run-summary`: pass counts per run;
- `case-summary`: pass counts per model/configuration/case;
- `unstable-cases`: cases whose repeated attempts disagree on strict,
  semantic or protocol pass;
- `shared-failures`: failure codes observed for the same case on more than one
  model;
- `provider-distribution`: grouped provider token and thinking diagnostics;
- `configuration-summary`: pass counts per model/configuration fingerprint.

The comparison report is a derived human-readable synthesis. It includes:

- model-level strict, semantic and protocol pass counts;
- optional per-configuration summaries;
- cases with different strict-pass rates across models;
- per-model details for the most distinguishing cases;
- shared failure codes;
- unstable repeated cases;
- grouped provider diagnostics;
- source run paths for inspection.

It deliberately does not assign a global model score.

## Compatibility

The current importer accepts only complete runs with matching
`configuration.json`, `manifest.json` and `results.jsonl` counts. Incomplete or
incompatible directories are skipped with a diagnostic.

Historical runs whose structured artifacts do not match this contract should be
reindexed only after an explicit compatibility decision. The first tranche does
not infer missing configuration fields from directory names.

## Example Queries

```sql
SELECT
    model,
    SUM(strict_pass) AS strict_passes,
    SUM(semantic_pass) AS semantic_passes,
    SUM(protocol_pass) AS protocol_passes,
    COUNT(*) AS attempts
FROM attempts
JOIN runs USING (run_id)
GROUP BY model;
```

Equivalent predefined view:

```sql
SELECT * FROM run_pass_summary;
```

```sql
SELECT
    model,
    case_id,
    failure_code,
    COUNT(*) AS occurrences
FROM attempts
JOIN runs USING (run_id)
JOIN failures USING (attempt_id)
GROUP BY model, case_id, failure_code;
```

Equivalent predefined view for cross-model failures:

```sql
SELECT * FROM shared_failures;
```

```sql
SELECT
    model,
    closed_output_limit,
    closed_output_limit_source,
    COUNT(*) AS attempts
FROM attempts
JOIN runs USING (run_id)
GROUP BY model, closed_output_limit, closed_output_limit_source;
```

Equivalent predefined view for configuration comparison:

```sql
SELECT * FROM configuration_summary;
```

Find unstable cases within a repeated run:

```sql
SELECT * FROM unstable_cases;
```

Inspect provider token and thinking diagnostics:

```sql
SELECT * FROM provider_token_distribution;
```

## Limits

- There is no ORM and no general query API.
- The index currently handles the Foundation run contract, not arbitrary future
  suite formats.
- Schema migration is intentionally simple: schema version mismatch asks for a
  rebuild.
- CSV export is limited to predefined views; there is no arbitrary SQL export
  command.
- The Markdown comparison report is intentionally compact and derived from the
  index. Inspect run artifacts for evidence.
