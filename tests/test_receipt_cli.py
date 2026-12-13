import io
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from probe_llm_chat import cli
from probe_llm_chat.ollama import RunResult


def args(root: Path) -> list[str]:
    return ["--home", str(root), "ask", "--model", "demo", "--no-save"]


def test_ask_receipt_is_opt_in_and_does_not_save_conversation(tmp_path: Path):
    result = RunResult(
        response="PRIVATE RESPONSE",
        model="demo",
        total_duration_ns=1_000_000_000,
        eval_count=20,
        eval_duration_ns=500_000_000,
        provider_observation={"done": True},
        reported_model="demo",
    )
    receipt = tmp_path / "receipt.json"
    with (
        patch.object(cli, "generate", return_value=result) as generate,
        patch("probe_llm_chat.receipt._models_after", return_value=[]) as get,
        patch.object(cli.sys, "stdin", io.StringIO("PRIVATE PROMPT")),
    ):
        assert cli.main([*args(tmp_path), "--receipt", str(receipt)]) == 0
    generate.assert_called_once()
    get.assert_called_once_with()
    body = receipt.read_text(encoding="utf-8")
    assert "PRIVATE" not in body
    assert json.loads(body)["request"]["generation_tps"] == 40
    assert not (tmp_path / "runs").exists()
    with (
        patch.object(cli, "generate", return_value=result) as generate,
        patch("probe_llm_chat.receipt._models_after") as get,
        patch.object(cli.sys, "stdin", io.StringIO("PRIVATE PROMPT")),
    ):
        assert cli.main(args(tmp_path)) == 0
    generate.assert_called_once()
    get.assert_not_called()
    assert receipt.read_text(encoding="utf-8") == body


def test_existing_path_rejected_before_inference(tmp_path: Path):
    receipt = tmp_path / "receipt.json"
    receipt.write_text("original", encoding="utf-8")
    with (
        patch.object(cli, "generate") as generate,
        patch.object(cli.sys, "stdin", io.StringIO("prompt")),
    ):
        assert cli.main([*args(tmp_path), "--receipt", str(receipt)]) == 1
    generate.assert_not_called()
    assert receipt.read_text(encoding="utf-8") == "original"


def test_failed_generation_can_produce_receipt(tmp_path: Path):
    receipt = tmp_path / "receipt.json"
    with (
        patch.object(cli, "generate", side_effect=RuntimeError("PRIVATE ERROR")) as generate,
        patch("probe_llm_chat.receipt._models_after") as get,
        patch.object(cli.sys, "stdin", io.StringIO("PRIVATE PROMPT")),
    ):
        assert cli.main([*args(tmp_path), "--receipt", str(receipt)]) == 1
    generate.assert_called_once()
    get.assert_not_called()
    body = receipt.read_text(encoding="utf-8")
    assert json.loads(body)["request"]["status"] == "failed"
    assert "PRIVATE" not in body


def test_interrupted_generation_can_produce_receipt(tmp_path: Path):
    receipt = tmp_path / "receipt.json"
    with (
        patch.object(cli, "generate", side_effect=KeyboardInterrupt),
        patch("probe_llm_chat.receipt._models_after") as get,
        patch.object(cli.sys, "stdin", io.StringIO("prompt")),
        pytest.raises(KeyboardInterrupt),
    ):
        cli.main([*args(tmp_path), "--receipt", str(receipt)])
    get.assert_not_called()
    assert json.loads(receipt.read_text(encoding="utf-8"))["request"]["status"] == "interrupted"
