import json
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import pytest

from probe_llm_chat.ollama import RunResult, generate
from probe_llm_chat.receipt import _models_after, observe_after, write_receipt

STAMP = datetime(2026, 12, 13, tzinfo=UTC)
MODULE = "probe_llm_chat.receipt"
MODEL = "mistral:latest"


def result(done: bool | None = True, model: str | None = MODEL) -> RunResult:
    return RunResult(
        response="PRIVATE RESPONSE",
        model=MODEL,
        total_duration_ns=38_000_000_000,
        eval_count=192,
        eval_duration_ns=32_841_380_000,
        provider_observation={"done": done, "thinking": "PRIVATE THINKING"},
        reported_model=model,
    )


def write(path: Path, run: RunResult | None, *, interrupted: bool = False) -> dict:
    write_receipt(
        path,
        requested_model=MODEL,
        result=run,
        started_at=STAMP,
        ended_at=STAMP,
        elapsed_s=38.71,
        failure="interrupted" if interrupted else "failed",
    )
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.mark.parametrize("digest", ["sha256:original", "sha256:changed"])
def test_observation_never_proves_request_placement(tmp_path: Path, digest: str):
    path = tmp_path / "receipt.json"
    model = {
        "name": MODEL,
        "digest": digest,
        "size": 500,
        "size_vram": 0,
        "other": "PRIVATE PROVIDER FIELD",
    }
    with patch(f"{MODULE}._models_after", return_value=[model]) as get:
        report = write(path, result())
    get.assert_called_once_with()
    request = report["request"]
    assert request["status"] == "complete"
    assert request["reported_model"] == MODEL
    assert request["generation_tps"] == pytest.approx(5.8463, rel=0.001)
    assert request["client_duration_s"] == 38.71
    assert report["observed_after"]["digest"] == digest
    assert report["observed_after"]["vram_bytes"] == 0
    assert report["observed_after"]["request_link"] == "not_established"
    assert report["placement_during_request"] == report["cause"] == "unknown"
    assert "PRIVATE" not in path.read_text(encoding="utf-8")


@pytest.mark.parametrize("done", [False, None])
def test_incomplete_response_hides_final_metrics(tmp_path: Path, done: bool | None):
    with patch(f"{MODULE}._models_after") as get:
        report = write(tmp_path / "receipt.json", result(done))
    get.assert_not_called()
    request = report["request"]
    assert request["status"] == "incomplete"
    for key in ("eval_count", "eval_duration_ns", "total_duration_ns", "generation_tps"):
        assert request[key] is None
    assert report["observed_after"] is None


def test_missing_reported_model_is_not_replaced_by_requested_model(tmp_path: Path):
    with patch(f"{MODULE}._models_after") as get:
        report = write(tmp_path / "receipt.json", result(model=None))
    get.assert_not_called()
    assert report["request"]["reported_model"] is None
    assert report["request"]["requested_model"] == MODEL
    assert report["request"]["eval_count"] == 192


@pytest.mark.parametrize("interrupted", [False, True])
def test_failure_receipt(tmp_path: Path, interrupted: bool):
    with patch(f"{MODULE}._models_after") as get:
        report = write(tmp_path / "receipt.json", None, interrupted=interrupted)
    get.assert_not_called()
    assert report["request"]["status"] == ("interrupted" if interrupted else "failed")
    assert report["request"]["generation_tps"] is None
    assert report["observed_after"] is None


@pytest.mark.parametrize(
    "models,status",
    [
        ([], "no_matching_model"),
        ([{"name": "other"}], "no_matching_model"),
        ([{"name": MODEL}, {"name": MODEL}], "ambiguous"),
        ([{"unexpected": True}], "unavailable"),
        (OSError("PRIVATE ERROR"), "unavailable"),
    ],
    ids=["empty", "other", "duplicate", "malformed", "offline"],
)
def test_missing_or_ambiguous_observation_keeps_metrics(tmp_path: Path, models, status):
    with patch(f"{MODULE}._models_after", side_effect=[models]):
        report = write(tmp_path / "receipt.json", result())
    assert report["observed_after"]["status"] == status
    assert report["request"]["eval_count"] == 192
    assert report["cause"] == "unknown"
    assert "PRIVATE" not in json.dumps(report)


def test_invalid_memory_is_unknown():
    with patch(
        f"{MODULE}._models_after", return_value=[{"name": MODEL, "size": -1, "size_vram": True}]
    ):
        observation = observe_after(MODEL)
    assert observation["status"] == "observed"
    assert observation["size_bytes"] is None
    assert observation["vram_bytes"] is None


def test_existing_receipt_is_not_overwritten(tmp_path: Path):
    path = tmp_path / "receipt.json"
    path.write_text("original", encoding="utf-8")
    with pytest.raises(FileExistsError):
        write(path, None)
    assert path.read_text(encoding="utf-8") == "original"


@pytest.mark.parametrize(
    "status,data,valid",
    [
        (200, b'{"models":[]}', True),
        (503, b"{}", False),
        (200, b"[]", False),
        (200, b"invalid json", False),
        (200, b"x" * (1024 * 1024 + 1), False),
    ],
    ids=["ok", "http-error", "non-object", "invalid-json", "oversized"],
)
def test_post_request_http_contract(status, data, valid):
    with patch(f"{MODULE}.HTTPConnection") as connect:
        connection = connect.return_value
        response = connection.getresponse.return_value
        response.status = status
        response.read.return_value = data
        if valid:
            assert _models_after() == []
        else:
            with pytest.raises(ValueError):
                _models_after()
        connect.assert_called_once_with("127.0.0.1", 11434, timeout=3)
        connection.request.assert_called_once_with("GET", "/api/ps")
        connection.close.assert_called_once()


@pytest.mark.parametrize("reported", [None, MODEL])
def test_generate_keeps_actual_reported_model_separate(reported):
    body = {"response": "ok", "done": True}
    if reported is not None:
        body["model"] = reported
    with patch("probe_llm_chat.ollama.urlopen") as open_url:
        open_url.return_value.__enter__.return_value.read.return_value = json.dumps(body).encode()
        run = generate(model="requested", prompt="PRIVATE PROMPT")
    assert run.reported_model == reported
    assert run.model == (reported or "requested")
