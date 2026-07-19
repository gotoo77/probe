import json
from pathlib import Path

import pytest

from probe_llm_chat import characterization
from probe_llm_chat.characterization import prompt_hash, run_characterization
from probe_llm_chat.ollama import RunResult


def test_prompt_hash_is_stable() -> None:
    assert prompt_hash("abc") == prompt_hash("abc")
    assert prompt_hash("abc") != prompt_hash("abcd")


def test_run_characterization_writes_manifest_summary_and_raw_response(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    fixture = tmp_path / "prompts" / "demo" / "evaluation" / "demo.md"
    fixture.parent.mkdir(parents=True)
    fixture.write_text("---\ntitle: Demo\n---\n\nQuestion ?", encoding="utf-8")

    def fake_generate(**kwargs: object) -> RunResult:
        return RunResult(
            response="Réponse",
            model="demo:latest",
            total_duration_ns=1_000_000_000,
            eval_count=10,
            eval_duration_ns=500_000_000,
        )

    monkeypatch.setattr(characterization, "generate", fake_generate)

    campaign = run_characterization(
        root=tmp_path,
        prompts_root=tmp_path / "prompts",
        output_root=tmp_path / "characterizations",
        target="demo/evaluation",
        model="demo:latest",
        repeat=2,
        temperature=None,
    )

    manifest = json.loads((campaign.path / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["repeat"] == 2
    assert len(manifest["observations"]) == 2
    assert (campaign.path / "summary.md").is_file()
    assert (campaign.path / "demo" / "evaluation" / "demo" / "repeat-1.md").is_file()
