from probe_llm_chat.ollama import RunResult, observe_generate_payload


def test_tokens_per_second() -> None:
    result = RunResult(
        response="ok",
        model="demo",
        total_duration_ns=None,
        eval_count=50,
        eval_duration_ns=2_000_000_000,
    )
    assert result.tokens_per_second == 25.0


def test_observe_generate_payload_detects_thinking_without_visible_response() -> None:
    observation = observe_generate_payload(
        {
            "model": "qwen3:4b",
            "response": "",
            "thinking": "Je dois répondre OUI.",
            "done": True,
            "done_reason": "stop",
            "eval_count": 16,
            "prompt_eval_count": 24,
        }
    )

    assert observation["content_present"] is False
    assert observation["thinking_present"] is True
    assert observation["generated_tokens_without_visible_content"] is True
    assert observation["thinking_without_final_answer"] is True
    assert observation["done_reason"] == "stop"
