from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_RUNS_DIR = Path("runs")
DEFAULT_INTERACTIVE_RUNS_DIR = Path("runs/interactive")
DEFAULT_CHARACTERIZATIONS_DIR = Path("characterizations")
DEFAULT_SAVE_RUNS = True
DEFAULT_SAVE_INTERACTIVE = True
DEFAULT_CHAT_TIMEOUT_SECONDS = 900
DEFAULT_RESPONSE_PREFIX = True
DEFAULT_CHAT_RESPONSE_PREFIX = False
DEFAULT_COLOR_OUTPUT = "auto"
DEFAULT_ASSISTANT_COLOR = "cyan"
DEFAULT_VERBOSITY = "normal"


@dataclass(frozen=True, slots=True)
class ProbeConfig:
    default_model: str | None = None
    runs_dir: Path = DEFAULT_RUNS_DIR
    interactive_runs_dir: Path = DEFAULT_INTERACTIVE_RUNS_DIR
    characterizations_dir: Path = DEFAULT_CHARACTERIZATIONS_DIR
    save_runs: bool = DEFAULT_SAVE_RUNS
    save_interactive: bool = DEFAULT_SAVE_INTERACTIVE
    chat_timeout_seconds: int = DEFAULT_CHAT_TIMEOUT_SECONDS
    response_prefix: bool = DEFAULT_RESPONSE_PREFIX
    chat_response_prefix: bool = DEFAULT_CHAT_RESPONSE_PREFIX
    color_output: str = DEFAULT_COLOR_OUTPUT
    assistant_color: str = DEFAULT_ASSISTANT_COLOR
    verbosity: str = DEFAULT_VERBOSITY


def load_probe_config(root: Path, explicit_path: Path | None = None) -> ProbeConfig:
    data: dict[str, Any] = {}
    pyproject = root / "pyproject.toml"
    if pyproject.exists():
        data.update(_read_pyproject_config(pyproject))

    local = explicit_path or root / "probe.local.toml"
    if local.exists():
        data.update(_read_toml(local))

    return ProbeConfig(
        default_model=_optional_str(data.get("default_model")),
        runs_dir=_path_value(data.get("runs_dir"), DEFAULT_RUNS_DIR),
        interactive_runs_dir=_path_value(
            data.get("interactive_runs_dir"),
            DEFAULT_INTERACTIVE_RUNS_DIR,
        ),
        characterizations_dir=_path_value(
            data.get("characterizations_dir"),
            DEFAULT_CHARACTERIZATIONS_DIR,
        ),
        save_runs=_bool_value(data.get("save_runs"), DEFAULT_SAVE_RUNS),
        save_interactive=_bool_value(data.get("save_interactive"), DEFAULT_SAVE_INTERACTIVE),
        chat_timeout_seconds=_int_value(
            data.get("chat_timeout_seconds"),
            DEFAULT_CHAT_TIMEOUT_SECONDS,
        ),
        response_prefix=_bool_value(data.get("response_prefix"), DEFAULT_RESPONSE_PREFIX),
        chat_response_prefix=_bool_value(
            data.get("chat_response_prefix"),
            DEFAULT_CHAT_RESPONSE_PREFIX,
        ),
        color_output=_choice_value(
            data.get("color_output"), DEFAULT_COLOR_OUTPUT, {"auto", "always", "never"}
        ),
        assistant_color=_choice_value(
            data.get("assistant_color"),
            DEFAULT_ASSISTANT_COLOR,
            {"black", "red", "green", "yellow", "blue", "magenta", "cyan", "white"},
        ),
        verbosity=_str_value(data.get("verbosity"), DEFAULT_VERBOSITY),
    )


def resolve_storage_dir(root: Path, value: Path) -> Path:
    return value if value.is_absolute() else root / value


def _read_pyproject_config(path: Path) -> dict[str, Any]:
    data = _read_toml(path)
    tool = data.get("tool", {})
    if not isinstance(tool, dict):
        return {}
    probe = tool.get("probe", {})
    return dict(probe) if isinstance(probe, dict) else {}


def _read_toml(path: Path) -> dict[str, Any]:
    with path.open("rb") as file:
        data = tomllib.load(file)
    return dict(data)


def _optional_str(value: object) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _str_value(value: object, default: str) -> str:
    return value.strip() if isinstance(value, str) and value.strip() else default


def _choice_value(value: object, default: str, allowed: set[str]) -> str:
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in allowed:
            return normalized
    return default


def _bool_value(value: object, default: bool) -> bool:
    return value if isinstance(value, bool) else default


def _int_value(value: object, default: int) -> int:
    return value if isinstance(value, int) and value >= 0 else default


def _path_value(value: object, default: Path) -> Path:
    if isinstance(value, str) and value.strip():
        return Path(value.strip()).expanduser()
    return default
