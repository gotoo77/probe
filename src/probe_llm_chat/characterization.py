from __future__ import annotations

import hashlib
import json
import time
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from probe_llm_chat.models import Prompt
from probe_llm_chat.ollama import generate
from probe_llm_chat.prompts import discover_prompts, prompt_body


@dataclass(frozen=True, slots=True)
class CharacterizationObservation:
    fixture: str
    repeat_index: int
    prompt_sha256: str
    model: str
    backend: str
    timestamp: str
    wall_seconds: float
    total_duration_ns: int | None
    eval_count: int | None
    eval_duration_ns: int | None
    tokens_per_second: float | None
    response_path: str
    error: str | None = None


@dataclass(frozen=True, slots=True)
class CharacterizationCampaign:
    path: Path
    observations: list[CharacterizationObservation]


def run_characterization(
    *,
    root: Path,
    prompts_root: Path,
    output_root: Path,
    target: str,
    model: str,
    repeat: int,
    temperature: float | None,
) -> CharacterizationCampaign:
    fixtures = resolve_fixtures(prompts_root, target)
    if repeat < 1:
        raise RuntimeError("--repeat doit être >= 1.")
    if not fixtures:
        raise RuntimeError(f"Aucune fixture trouvée: {target}")

    campaign_dir = unique_campaign_dir(output_root, model)
    campaign_dir.mkdir(parents=True, exist_ok=False)
    observations: list[CharacterizationObservation] = []
    options = {"temperature": temperature} if temperature is not None else None

    for fixture in fixtures:
        text = prompt_body(prompts_root / fixture.path).rstrip()
        fixture_dir = campaign_dir / fixture.path.with_suffix("")
        fixture_dir.mkdir(parents=True, exist_ok=True)
        digest = prompt_hash(text)
        for index in range(1, repeat + 1):
            timestamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            response_rel = fixture.path.with_suffix("") / f"repeat-{index}.md"
            response_path = campaign_dir / response_rel
            start = time.perf_counter()
            error: str | None = None
            response = ""
            result_model = model
            total_duration_ns = None
            eval_count = None
            eval_duration_ns = None
            tokens_per_second = None
            try:
                result = generate(model=model, prompt=text, options=options)
                response = result.response
                result_model = result.model
                total_duration_ns = result.total_duration_ns
                eval_count = result.eval_count
                eval_duration_ns = result.eval_duration_ns
                tokens_per_second = result.tokens_per_second
            except RuntimeError as exc:
                error = str(exc)
            wall_seconds = time.perf_counter() - start
            write_raw_response(
                response_path,
                fixture=fixture.relative_label,
                model=result_model,
                timestamp=timestamp,
                repeat_index=index,
                response=response,
                error=error,
            )
            observations.append(
                CharacterizationObservation(
                    fixture=fixture.relative_label,
                    repeat_index=index,
                    prompt_sha256=digest,
                    model=result_model,
                    backend="ollama",
                    timestamp=timestamp,
                    wall_seconds=round(wall_seconds, 3),
                    total_duration_ns=total_duration_ns,
                    eval_count=eval_count,
                    eval_duration_ns=eval_duration_ns,
                    tokens_per_second=(
                        round(tokens_per_second, 2) if tokens_per_second is not None else None
                    ),
                    response_path=response_rel.as_posix(),
                    error=error,
                )
            )

    write_manifest(
        campaign_dir,
        root=root,
        target=target,
        model=model,
        repeat=repeat,
        observations=observations,
    )
    write_summary(campaign_dir, model=model, target=target, observations=observations)
    return CharacterizationCampaign(path=campaign_dir, observations=observations)


def resolve_fixtures(prompts_root: Path, target: str) -> list[Prompt]:
    prompts = discover_prompts(prompts_root)
    normalized = target.removesuffix(".md")
    matches = [
        prompt
        for prompt in prompts
        if prompt.relative_label == target
        or prompt.relative_label.removesuffix(".md") == normalized
        or prompt.relative_label.startswith(f"{normalized}/")
    ]
    return [prompt for prompt in matches if prompt.relative_label.startswith("demo/evaluation/")]


def unique_campaign_dir(output_root: Path, model: str) -> Path:
    today = datetime.now(UTC).strftime("%Y-%m-%d")
    safe_model = model.replace(":", "-").replace("/", "-")
    base = output_root / f"{today}-{safe_model}"
    if not base.exists():
        return base
    index = 2
    while True:
        candidate = output_root / f"{today}-{safe_model}-{index}"
        if not candidate.exists():
            return candidate
        index += 1


def prompt_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def write_raw_response(
    path: Path,
    *,
    fixture: str,
    model: str,
    timestamp: str,
    repeat_index: int,
    response: str,
    error: str | None,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = [
        "---",
        f"fixture: {fixture}",
        f"model: {model}",
        f"timestamp: {timestamp}",
        f"repeat_index: {repeat_index}",
        f"error: {json.dumps(error, ensure_ascii=False) if error else ''}",
        "---",
        "",
        response.rstrip(),
        "",
    ]
    path.write_text("\n".join(body), encoding="utf-8")


def write_manifest(
    path: Path,
    *,
    root: Path,
    target: str,
    model: str,
    repeat: int,
    observations: list[CharacterizationObservation],
) -> None:
    manifest = {
        "kind": "probe-characterization-campaign",
        "created_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "root": str(root),
        "target": target,
        "requested_model": model,
        "repeat": repeat,
        "observations": [asdict(observation) for observation in observations],
    }
    (path / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def write_summary(
    path: Path,
    *,
    model: str,
    target: str,
    observations: list[CharacterizationObservation],
) -> None:
    errors = [observation for observation in observations if observation.error]
    successful = [observation for observation in observations if not observation.error]
    avg_wall = (
        sum(observation.wall_seconds for observation in successful) / len(successful)
        if successful
        else None
    )
    avg_speed_values = [
        observation.tokens_per_second
        for observation in successful
        if observation.tokens_per_second is not None
    ]
    avg_speed = sum(avg_speed_values) / len(avg_speed_values) if avg_speed_values else None
    lines = [
        "# Characterization Campaign",
        "",
        f"- Model: `{model}`",
        f"- Target: `{target}`",
        f"- Executions: {len(observations)}",
        f"- Successful executions: {len(successful)}",
        f"- Errors: {len(errors)}",
    ]
    if avg_wall is not None:
        lines.append(f"- Average wall time: {avg_wall:.2f}s")
    if avg_speed is not None:
        lines.append(f"- Average generation speed: {avg_speed:.2f} tok/s")
    lines.extend(
        [
            "",
            "## Review Matrix",
            "",
            "| Fixture | Repeat | Response | Error |",
            "| --- | ---: | --- | --- |",
        ]
    )
    for observation in observations:
        error = observation.error or ""
        lines.append(
            f"| `{observation.fixture}` | {observation.repeat_index} | "
            f"[raw]({observation.response_path}) | {error} |"
        )
    lines.extend(
        [
            "",
            "## Observed behaviour",
            "",
            "- Human review pending.",
            "- Record concrete observations here without converting them into scores.",
            "",
            "## Interpretation limits",
            "",
            "- This campaign is observational and model/context specific.",
            "- Repetitions expose variability but do not imply a ranking.",
            "- Conclusions remain the responsibility of the reviewer.",
            "",
        ]
    )
    (path / "summary.md").write_text("\n".join(lines), encoding="utf-8")
