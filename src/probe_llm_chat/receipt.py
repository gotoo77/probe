"""Opt-in execution receipt. No conversation or causal attribution."""

from __future__ import annotations

import json
import math
from datetime import UTC, datetime
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal

from probe_llm_chat.ollama import RunResult

_LIMIT = 1024 * 1024


def latest_receipt_path() -> Path:
    return Path.home() / ".noema-receipts" / "latest.json"


def _publish_latest(path: Path, payload: str) -> None:
    path.parent.mkdir(mode=0o700, exist_ok=True)
    if path.parent.is_symlink() or path.is_symlink():
        raise OSError("invalid receipt path")
    temporary: Path | None = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as stream:
            temporary = Path(stream.name)
            stream.write(payload)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _nonnegative_int(value: object) -> int | None:
    return value if type(value) is int and value >= 0 else None


def _models_after() -> list[object]:
    connection = HTTPConnection("127.0.0.1", 11434, timeout=3)
    try:
        connection.request("GET", "/api/ps")
        response = connection.getresponse()
        if response.status != 200:
            raise ValueError("unexpected status")
        data = response.read(_LIMIT + 1)
        if len(data) > _LIMIT:
            raise ValueError("response too large")
        body = json.loads(data)
        models = body.get("models") if isinstance(body, dict) else None
        if not isinstance(models, list):
            raise ValueError("invalid response")
        return models
    finally:
        connection.close()


def observe_after(model: str) -> dict[str, object]:
    """A later model observation, never proof of placement during the request."""
    observation: dict[str, object] = {
        "source": "/api/ps",
        "status": "unavailable",
        "request_link": "not_established",
    }
    try:
        matches = []
        for entry in _models_after():
            if not isinstance(entry, dict) or not isinstance(entry.get("name"), str):
                raise ValueError("invalid model")
            if entry["name"] == model:
                matches.append(entry)
        if len(matches) == 1:
            match = matches[0]
            digest = match.get("digest")
            observation.update(
                status="observed",
                model=model,
                digest=digest if isinstance(digest, str) and digest else None,
                size_bytes=_nonnegative_int(match.get("size")),
                vram_bytes=_nonnegative_int(match.get("size_vram")),
            )
        else:
            observation["status"] = "ambiguous" if matches else "no_matching_model"
    except (OSError, HTTPException, ValueError):
        pass
    observation["checked_at"] = datetime.now(UTC).isoformat()
    return observation


def _generation_rate(count: int | None, duration: int | None) -> float | None:
    if count is None or duration is None or duration == 0:
        return None
    try:
        rate = count / duration * 1_000_000_000
    except OverflowError:
        return None
    return rate if math.isfinite(rate) else None


def write_receipt(
    path: Path,
    *,
    requested_model: str,
    result: RunResult | None,
    started_at: datetime,
    ended_at: datetime,
    elapsed_s: float,
    failure: Literal["failed", "interrupted"] = "failed",
    replace_latest: bool = False,
) -> None:
    complete = result is not None and (result.provider_observation or {}).get("done") is True
    model = result.reported_model if result is not None else None
    count = _nonnegative_int(result.eval_count) if complete and result is not None else None
    duration = (
        _nonnegative_int(result.eval_duration_ns) if complete and result is not None else None
    )
    total = _nonnegative_int(result.total_duration_ns) if complete and result is not None else None
    status = failure if result is None else "complete" if complete else "incomplete"
    report = {
        "schema": "probe.execution-receipt.v1",
        "request": {
            "source": "/api/generate",
            "requested_model": requested_model,
            "reported_model": model,
            "status": status,
            "started_at": started_at.astimezone(UTC).isoformat(),
            "ended_at": ended_at.astimezone(UTC).isoformat(),
            "client_duration_s": elapsed_s,
            "eval_count": count,
            "eval_duration_ns": duration,
            "total_duration_ns": total,
            "generation_tps": _generation_rate(count, duration),
        },
        "observed_after": observe_after(model) if complete and model else None,
        "placement_during_request": "unknown",
        "cause": "unknown",
    }
    payload = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if replace_latest:
        if path != latest_receipt_path():
            raise OSError("invalid latest receipt path")
        _publish_latest(path, payload)
    else:
        # Explicit exports retain exclusive creation.
        with path.open("x", encoding="utf-8") as stream:
            stream.write(payload)
