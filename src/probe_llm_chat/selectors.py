from __future__ import annotations

import shutil
import subprocess
import sys
from collections.abc import Sequence


class SelectionError(RuntimeError):
    """Raised when a choice cannot be made."""


def select_item(items: Sequence[str], *, prompt: str) -> str:
    if not items:
        raise SelectionError("Aucun élément disponible.")

    if shutil.which("fzf"):
        completed = subprocess.run(
            ["fzf", "--prompt", f"{prompt}> ", "--height", "60%", "--reverse"],
            input="\n".join(items),
            text=True,
            stdout=subprocess.PIPE,
            check=False,
        )
        if completed.returncode == 0 and completed.stdout.strip():
            return completed.stdout.strip()
        if completed.returncode == 130:
            raise SelectionError("Sélection annulée.")

    if not sys.stdin.isatty():
        raise SelectionError("fzf est absent et aucun terminal interactif n'est disponible.")

    print(f"\n{prompt} :")
    for index, item in enumerate(items, start=1):
        print(f"{index:>2}) {item}")

    while True:
        raw = input("#? ").strip()
        try:
            selected = int(raw)
        except ValueError:
            print("Entre un numéro valide.")
            continue
        if 1 <= selected <= len(items):
            return items[selected - 1]
        print("Choix hors plage.")
