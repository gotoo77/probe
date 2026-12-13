from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass
from typing import Any
from urllib.error import URLError
from urllib.request import Request, urlopen


@dataclass(frozen=True, slots=True)
class RunResult:
    response: str
    model: str
    total_duration_ns: int | None
    eval_count: int | None
    eval_duration_ns: int | None
    provider_observation: dict[str, Any] | None = None
    reported_model: str | None = None

    @property
    def tokens_per_second(self) -> float | None:
        if not self.eval_count or not self.eval_duration_ns:
            return None
        seconds = self.eval_duration_ns / 1_000_000_000
        return self.eval_count / seconds if seconds else None


def list_models() -> list[str]:
    if not shutil.which("ollama"):
        raise RuntimeError("La commande ollama est introuvable.")
    completed = subprocess.run(["ollama", "list"], text=True, capture_output=True, check=False)
    if completed.returncode != 0:
        raise RuntimeError(completed.stderr.strip() or "Échec de ollama list.")
    return [line.split()[0] for line in completed.stdout.splitlines()[1:] if line.split()]


def model_details(model: str) -> dict[str, Any] | None:
    if not shutil.which("ollama"):
        return None
    completed = subprocess.run(
        ["ollama", "show", model, "--json"],
        text=True,
        capture_output=True,
        check=False,
    )
    if completed.returncode != 0:
        return None
    try:
        data = json.loads(completed.stdout)
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def generate(
    *,
    model: str,
    prompt: str,
    host: str = "http://127.0.0.1:11434",
    options: dict[str, Any] | None = None,
    timeout_s: float = 3600.0,
) -> RunResult:
    payload: dict[str, Any] = {"model": model, "prompt": prompt, "stream": False}
    if options:
        payload["options"] = options
    request = Request(
        f"{host.rstrip('/')}/api/generate",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=timeout_s) as response:
            body = json.loads(response.read().decode("utf-8"))
    except TimeoutError as exc:
        raise RuntimeError(f"Timeout Ollama après {timeout_s:g}s sur {host}.") from exc
    except URLError as exc:
        raise RuntimeError(f"Impossible de joindre Ollama sur {host}: {exc}") from exc

    reported_model = body.get("model")
    return RunResult(
        response=str(body.get("response", "")),
        model=str(body.get("model", model)),
        total_duration_ns=_optional_int(body.get("total_duration")),
        eval_count=_optional_int(body.get("eval_count")),
        eval_duration_ns=_optional_int(body.get("eval_duration")),
        provider_observation=observe_generate_payload(body),
        reported_model=(
            reported_model if isinstance(reported_model, str) and reported_model else None
        ),
    )


def _optional_int(value: object) -> int | None:
    return value if type(value) is int and value >= 0 else None


def observe_generate_payload(body: dict[str, Any]) -> dict[str, Any]:
    response = str(body.get("response", ""))
    thinking = str(body.get("thinking", ""))
    eval_count = _optional_int(body.get("eval_count"))
    prompt_eval_count = _optional_int(body.get("prompt_eval_count"))
    return {
        "api": "ollama.generate",
        "done": body.get("done") if isinstance(body.get("done"), bool) else None,
        "done_reason": (
            body.get("done_reason") if isinstance(body.get("done_reason"), str) else None
        ),
        "selected_field": "response",
        "content_present": bool(response),
        "content_size_bytes": len(response.encode("utf-8")),
        "thinking_present": bool(thinking),
        "thinking_size_bytes": len(thinking.encode("utf-8")),
        "generated_tokens": eval_count,
        "prompt_tokens": prompt_eval_count,
        "generated_tokens_without_visible_content": bool(eval_count and not response),
        "thinking_without_final_answer": bool(thinking and not response),
        "payload_keys": sorted(str(key) for key in body),
    }
