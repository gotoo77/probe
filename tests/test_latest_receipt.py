import io
import json
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import pytest

from probe_llm_chat import cli
from probe_llm_chat.ollama import RunResult
from probe_llm_chat.receipt import latest_receipt_path, write_receipt

STAMP = datetime(2026, 12, 13, tzinfo=UTC)
MODULE = "probe_llm_chat.receipt"


def write_latest(path: Path, model: str) -> None:
    write_receipt(
        path,
        requested_model=model,
        result=None,
        started_at=STAMP,
        ended_at=STAMP,
        elapsed_s=1.0,
        replace_latest=True,
    )


def test_stable_path_uses_home(tmp_path: Path):
    with patch.object(Path, "home", return_value=tmp_path):
        assert latest_receipt_path() == tmp_path / ".noema-receipts" / "latest.json"


def test_latest_replaces_previous_receipt(tmp_path: Path):
    path = tmp_path / "shared" / "latest.json"
    with patch(f"{MODULE}.latest_receipt_path", return_value=path):
        write_latest(path, "first")
        write_latest(path, "second")
    report = json.loads(path.read_text(encoding="utf-8"))
    assert report["request"]["requested_model"] == "second"
    assert list(path.parent.iterdir()) == [path]


def test_failed_replace_preserves_previous_receipt(tmp_path: Path):
    path = tmp_path / "shared" / "latest.json"
    with patch(f"{MODULE}.latest_receipt_path", return_value=path):
        write_latest(path, "first")
        original = path.read_bytes()
        with (
            patch.object(Path, "replace", side_effect=OSError("locked")),
            pytest.raises(OSError),
        ):
            write_latest(path, "second")
    assert path.read_bytes() == original
    assert list(path.parent.iterdir()) == [path]


def test_replace_is_restricted_to_stable_path(tmp_path: Path):
    with (
        patch(f"{MODULE}.latest_receipt_path", return_value=tmp_path / "latest.json"),
        pytest.raises(OSError),
    ):
        write_latest(tmp_path / "other.json", "model")


def test_ask_shares_only_with_explicit_flag(tmp_path: Path):
    path = tmp_path / "shared" / "latest.json"
    result = RunResult(
        response="PRIVATE RESPONSE",
        model="demo",
        total_duration_ns=1_000_000_000,
        eval_count=20,
        eval_duration_ns=500_000_000,
        provider_observation={"done": True},
        reported_model="demo",
    )
    args = ["--home", str(tmp_path), "ask", "--model", "demo", "--no-save"]
    with (
        patch.object(cli, "latest_receipt_path", return_value=path),
        patch(f"{MODULE}.latest_receipt_path", return_value=path),
        patch.object(cli, "generate", return_value=result) as generate,
        patch(f"{MODULE}._models_after", return_value=[]) as get,
        patch.object(cli.sys, "stdin", io.StringIO("PRIVATE PROMPT")),
    ):
        assert cli.main([*args, "--latest-receipt"]) == 0
    generate.assert_called_once()
    get.assert_called_once()
    original = path.read_text(encoding="utf-8")
    assert "PRIVATE" not in original
    with (
        patch.object(cli, "generate", return_value=result),
        patch(f"{MODULE}._models_after") as get,
        patch.object(cli.sys, "stdin", io.StringIO("PRIVATE PROMPT")),
    ):
        assert cli.main(args) == 0
    get.assert_not_called()
    assert path.read_text(encoding="utf-8") == original
    assert not (tmp_path / "runs").exists()


def test_explicit_and_latest_receipts_are_mutually_exclusive():
    with pytest.raises(SystemExit) as exc:
        cli.build_parser().parse_args(["ask", "--receipt", "other.json", "--latest-receipt"])
    assert exc.value.code == 2
