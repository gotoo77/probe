import subprocess

import pytest

from probe_llm_chat import selectors


def test_select_item_keeps_fzf_stderr_interactive(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, object]] = []

    def fake_which(name: str) -> str | None:
        return "/usr/bin/fzf" if name == "fzf" else None

    def fake_run(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append(kwargs)
        return subprocess.CompletedProcess(args=["fzf"], returncode=0, stdout="run\n")

    monkeypatch.setattr("probe_llm_chat.selectors.shutil.which", fake_which)
    monkeypatch.setattr("probe_llm_chat.selectors.subprocess.run", fake_run)

    assert selectors.select_item(["run", "list"], prompt="Action") == "run"
    assert calls[0]["stdout"] is subprocess.PIPE
    assert "capture_output" not in calls[0]
