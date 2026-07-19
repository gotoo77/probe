from __future__ import annotations

from dataclasses import dataclass

from probe_llm_chat.ollama import RunResult


@dataclass(frozen=True, slots=True)
class ChatStyle:
    width: int = 48
    provider: str = "Ollama"


DEFAULT_STYLE = ChatStyle()


def header(*, model: str, timeout: str, style: ChatStyle = DEFAULT_STYLE) -> str:
    line = "─" * style.width
    return "\n".join(
        [
            "",
            line,
            f"Probe • {model}",
            f"Provider: {style.provider} • timeout {timeout}",
            "Commands: /help  /model  /metrics  /clear  /quit",
            line,
        ]
    )


def help_text() -> str:
    return "\n".join(
        [
            "",
            "System",
            "/help     affiche cette aide",
            "/model    affiche le modèle courant",
            "/metrics  affiche les dernières métriques",
            "/clear    nettoie l'écran",
            "/quit     termine la session",
        ]
    )


def user_prompt() -> str:
    return "\nYou\n> "


def assistant_turn(response: str, metrics: str) -> str:
    return "\n".join(["", "Assistant", "", response, "", "─" * 28, metrics])


def brief_metrics(result: RunResult, elapsed: str) -> str:
    parts = [elapsed]
    if result.eval_count is not None:
        parts.append(f"{result.eval_count} tok")
    if result.tokens_per_second is not None:
        parts.append(f"{result.tokens_per_second:.0f} tok/s")
    return " · ".join(parts)
