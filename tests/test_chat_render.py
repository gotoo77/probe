from probe_llm_chat import chat_render
from probe_llm_chat.ollama import RunResult


def test_header_shows_provider_and_commands() -> None:
    text = chat_render.header(model="demo", timeout="15m00.0s")

    assert "Probe • demo" in text
    assert "Provider: Ollama • timeout 15m00.0s" in text
    assert "Commands: /help  /model  /metrics  /clear  /quit" in text


def test_assistant_turn_adds_spacing_and_separator() -> None:
    assert chat_render.assistant_turn("Bonjour", "542ms · 19 tok") == "\n".join(
        [
            "",
            "Assistant",
            "",
            "Bonjour",
            "",
            "────────────────────────────",
            "542ms · 19 tok",
        ]
    )


def test_brief_metrics() -> None:
    result = RunResult(
        response="ok",
        model="demo",
        total_duration_ns=None,
        eval_count=19,
        eval_duration_ns=250_000_000,
    )

    assert chat_render.brief_metrics(result, "542ms") == "542ms · 19 tok · 76 tok/s"
