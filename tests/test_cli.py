from datetime import UTC, datetime
from pathlib import Path

import pytest

from probe_llm_chat import cli
from probe_llm_chat.cli import (
    ChatMessage,
    append_input_file,
    chat_response_config,
    ensure_inside,
    experiment_output_limit,
    format_brief_metrics,
    format_model_response,
    format_ns,
    format_seconds,
    is_reasoning_model,
    normalize_new_prompt_path,
    normalize_prompt_path,
    render_chat_prompt,
    resolve_closed_output_limit,
    run_text,
    save_chat_run,
)
from probe_llm_chat.config import ProbeConfig
from probe_llm_chat.micro_model import ExperimentCase
from probe_llm_chat.ollama import RunResult


class FakeStdin:
    def isatty(self) -> bool:
        return False

    def read(self) -> str:
        return "prompt"


def test_normalize_prompt_path() -> None:
    assert normalize_prompt_path("demo/reasoning/demo") == Path("demo/reasoning/demo.md")
    assert normalize_prompt_path("demo/reasoning/demo.md") == Path("demo/reasoning/demo.md")


def test_normalize_new_prompt_path_defaults_to_myprompts() -> None:
    assert normalize_new_prompt_path("idee") == Path("myprompts/idee.md")
    assert normalize_new_prompt_path("demo/idee") == Path("demo/idee.md")


def test_ensure_inside_rejects_parent_escape(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="rester dans"):
        ensure_inside(tmp_path, Path("../outside.md"))


def test_append_input_file_adds_context(tmp_path: Path) -> None:
    input_path = tmp_path / "context.txt"
    input_path.write_text("contexte", encoding="utf-8")

    assert append_input_file("prompt", input_path) == "prompt\n\n---\n\nCONTENU FOURNI :\ncontexte"


def test_run_text_uses_stdin_prompt(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    calls: list[dict[str, object]] = []

    def fake_generate(**kwargs: object) -> RunResult:
        calls.append(kwargs)
        return RunResult(
            response="réponse",
            model="demo",
            total_duration_ns=None,
            eval_count=None,
            eval_duration_ns=None,
        )

    monkeypatch.setattr(cli, "generate", fake_generate)

    assert (
        run_text(
            root=tmp_path,
            text="Explique simplement uv",
            model="demo",
            temperature=0.2,
            input_path=None,
            save=False,
            runs_dir=Path("runs"),
            config=ProbeConfig(color_output="never"),
            prompt_label="stdin",
            prompt_name="stdin",
        )
        == 0
    )
    assert calls == [
        {
            "model": "demo",
            "prompt": "Explique simplement uv",
            "options": {"temperature": 0.2},
        }
    ]


def test_run_text_saves_to_configured_subdir(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    def fake_generate(**kwargs: object) -> RunResult:
        return RunResult(
            response="réponse",
            model="demo",
            total_duration_ns=None,
            eval_count=None,
            eval_duration_ns=None,
        )

    monkeypatch.setattr(cli, "generate", fake_generate)

    assert (
        run_text(
            root=tmp_path,
            text="prompt",
            model="demo",
            temperature=None,
            input_path=None,
            save=True,
            runs_dir=Path("runs/interactive"),
            config=ProbeConfig(color_output="never"),
            prompt_label="stdin",
            prompt_name="stdin",
        )
        == 0
    )

    saved = list((tmp_path / "runs" / "interactive").glob("*--stdin--demo.md"))
    assert len(saved) == 1
    assert "prompt: stdin" in saved[0].read_text(encoding="utf-8")
    assert "réponse" in saved[0].read_text(encoding="utf-8")


def test_ask_saves_by_default_and_no_save_disables_it(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "probe.local.toml"
    config_path.write_text('default_model = "demo"\nsave_runs = true\n', encoding="utf-8")

    def fake_generate(**kwargs: object) -> RunResult:
        return RunResult(
            response="réponse",
            model="demo",
            total_duration_ns=None,
            eval_count=None,
            eval_duration_ns=None,
        )

    monkeypatch.setattr(cli, "generate", fake_generate)
    monkeypatch.setattr("probe_llm_chat.cli.sys.stdin", FakeStdin())

    assert cli.main(["--home", str(tmp_path), "--config", str(config_path), "ask"]) == 0
    assert list((tmp_path / "runs").glob("*--stdin--demo.md"))

    for saved in (tmp_path / "runs").glob("*.md"):
        saved.unlink()
    assert (
        cli.main(["--home", str(tmp_path), "--config", str(config_path), "ask", "--no-save"]) == 0
    )
    assert not list((tmp_path / "runs").glob("*.md"))


def test_format_durations() -> None:
    assert format_seconds(0.123) == "123ms"
    assert format_seconds(2.345) == "2.3s"
    assert format_seconds(65.2) == "1m05.2s"
    assert format_ns(2_000_000_000) == "2.0s"


def test_format_brief_metrics() -> None:
    result = RunResult(
        response="ok",
        model="demo",
        total_duration_ns=None,
        eval_count=20,
        eval_duration_ns=500_000_000,
    )

    assert format_brief_metrics(result, 0.542) == "542ms · 20 tok · 40 tok/s"


def test_format_model_response_prefixes_model() -> None:
    assert (
        format_model_response(
            "Bonjour\nDeuxieme ligne",
            "mistral:latest",
            ProbeConfig(color_output="never"),
        )
        == "mistral:latest> Bonjour\n                Deuxieme ligne"
    )


def test_format_model_response_can_color_output() -> None:
    assert (
        format_model_response(
            "Bonjour",
            "demo",
            ProbeConfig(color_output="always", assistant_color="green"),
        )
        == "\033[32mdemo> Bonjour\033[0m"
    )


def test_format_model_response_prefix_can_be_disabled() -> None:
    assert (
        format_model_response(
            "Bonjour",
            "demo",
            ProbeConfig(response_prefix=False, color_output="never"),
        )
        == "Bonjour"
    )


def test_chat_response_config_uses_chat_prefix_flag() -> None:
    config = ProbeConfig(
        response_prefix=True,
        chat_response_prefix=False,
        color_output="never",
    )

    assert format_model_response("Bonjour", "demo", chat_response_config(config)) == "Bonjour"


def test_experiment_closed_output_limit_accounts_for_reasoning_models() -> None:
    case = ExperimentCase(
        id="instruction.yes",
        category="instruction_following",
        prompt="Réponds OUI.",
        evaluation={"type": "exact_match", "expected": "OUI"},
    )

    assert is_reasoning_model("deepseek-r1:8b", None) is True
    assert is_reasoning_model("qwen3:4b", None) is True
    assert is_reasoning_model("mistral:latest", None) is False
    assert (
        resolve_closed_output_limit(
            requested=None,
            model="deepseek-r1:8b",
            model_identity=None,
        )
        == 512
    )
    assert (
        resolve_closed_output_limit(
            requested=None,
            model="mistral:latest",
            model_identity=None,
        )
        == 16
    )
    assert (
        resolve_closed_output_limit(
            requested=64,
            model="deepseek-r1:8b",
            model_identity=None,
        )
        == 64
    )
    assert experiment_output_limit(case, closed_output_limit=512) == 512


def test_render_chat_prompt_keeps_history() -> None:
    prompt = render_chat_prompt(
        [
            ChatMessage("user", "Salut"),
            ChatMessage("assistant", "Bonjour"),
            ChatMessage("user", "Tu te souviens ?"),
        ]
    )

    assert "Utilisateur: Salut" in prompt
    assert "Assistant: Bonjour" in prompt
    assert prompt.endswith("Assistant:")


def test_save_chat_run_writes_transcript(tmp_path: Path) -> None:
    path = save_chat_run(
        root=tmp_path,
        runs_dir=Path("runs/interactive"),
        messages=[
            ChatMessage("user", "Salut"),
            ChatMessage("assistant", "Bonjour"),
        ],
        model="demo:latest",
        started_at=datetime(2026, 1, 2, tzinfo=UTC),
        exit_reason="quit",
    )

    assert path.parent == tmp_path / "runs" / "interactive"
    text = path.read_text(encoding="utf-8")
    assert "prompt: chat" in text
    assert "exit_reason: quit" in text
    assert "## Utilisateur" in text
    assert "Salut" in text


def test_command_chat_uses_noema_session_without_real_ollama(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    messages = iter(["/resource", "Salut", "/metrics", "/quit"])
    calls: list[dict[str, object]] = []

    def fake_generate(**kwargs: object) -> RunResult:
        calls.append(kwargs)
        return RunResult(
            response="Bonjour",
            model="demo",
            total_duration_ns=200_000_000,
            eval_count=4,
            eval_duration_ns=100_000_000,
        )

    def fake_read(_renderer: object, _timeout: int) -> str | None:
        return next(messages, None)

    monkeypatch.setattr(cli, "choose_model", lambda model, config: "demo")
    monkeypatch.setattr(cli, "generate", fake_generate)
    monkeypatch.setattr(cli, "read_noema_chat_message", fake_read)

    args = cli.argparse.Namespace(
        model=None,
        temperature=None,
        timeout=0,
        save=True,
        verbose=False,
    )

    assert (
        cli.command_chat(
            tmp_path,
            ProbeConfig(color_output="never", save_interactive=True),
            args,
        )
        == 0
    )

    captured = capsys.readouterr()
    assert "Probe · demo" in captured.out
    assert "Name: demo" in captured.out
    assert "Bonjour" in captured.out
    assert "Wall duration:" in captured.out
    assert calls[0]["model"] == "demo"
    saved = list((tmp_path / "runs" / "interactive").glob("*--chat--demo.md"))
    assert len(saved) == 1
    assert "Salut" in saved[0].read_text(encoding="utf-8")
