from __future__ import annotations

import shutil
import subprocess
from pathlib import Path


def _run_git(root: Path, args: list[str]) -> str:
    if not shutil.which("git"):
        raise RuntimeError("La commande git est introuvable.")
    completed = subprocess.run(
        ["git", "-C", str(root), *args],
        text=True,
        capture_output=True,
        check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError(completed.stderr.strip() or "Échec de la commande git.")
    return completed.stdout


def history(root: Path, path: Path) -> str:
    return _run_git(root, ["log", "--follow", "--oneline", "--", str(path)])


def diff(root: Path, path: Path) -> str:
    return _run_git(root, ["diff", "--", str(path)])
