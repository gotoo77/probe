from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class Prompt:
    path: Path
    name: str
    title: str
    tags: tuple[str, ...]
    language: str | None

    @property
    def relative_label(self) -> str:
        return self.path.as_posix()
