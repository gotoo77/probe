from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path

from probe_llm_chat.models import Prompt

_FRONT_MATTER = re.compile(r"\A---\s*\n(?P<meta>.*?)\n---\s*\n", re.DOTALL)
_CHOICE_SEPARATOR = "  "


def _parse_scalar(value: str) -> str:
    return value.strip().strip('"').strip("'")


def _parse_list(value: str) -> tuple[str, ...]:
    raw = value.strip()
    if raw.startswith("[") and raw.endswith("]"):
        raw = raw[1:-1]
    return tuple(_parse_scalar(part) for part in raw.split(",") if _parse_scalar(part))


def read_prompt(path: Path, root: Path) -> Prompt:
    text = path.read_text(encoding="utf-8")
    title = path.stem.replace("-", " ").title()
    tags: tuple[str, ...] = ()
    language: str | None = None

    match = _FRONT_MATTER.match(text)
    if match:
        for raw_line in match.group("meta").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or ":" not in line:
                continue
            key, value = line.split(":", 1)
            key = key.strip()
            if key == "title":
                title = _parse_scalar(value)
            elif key == "tags":
                tags = _parse_list(value)
            elif key == "language":
                language = _parse_scalar(value)

    return Prompt(
        path=path.relative_to(root),
        name=path.stem,
        title=title,
        tags=tags,
        language=language,
    )


def prompt_body(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    match = _FRONT_MATTER.match(text)
    return text[match.end() :] if match else text


def discover_prompts(root: Path) -> list[Prompt]:
    if not root.exists():
        return []
    return sorted(
        (read_prompt(path, root) for path in root.rglob("*.md") if path.is_file()),
        key=lambda prompt: prompt.relative_label,
    )


def render_choices(prompts: Iterable[Prompt]) -> list[str]:
    prompt_list = list(prompts)
    path_width = max((len(prompt.relative_label) for prompt in prompt_list), default=0)
    choices: list[str] = []
    for prompt in prompt_list:
        tags = ",".join(prompt.tags)
        suffix = f"  [{tags}]" if tags else ""
        path = prompt.relative_label.ljust(path_width)
        choices.append(f"{path}{_CHOICE_SEPARATOR}{prompt.title}{suffix}")
    return choices


def choice_relative_label(choice: str) -> str:
    return choice.split(_CHOICE_SEPARATOR, 1)[0].strip()
