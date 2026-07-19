from pathlib import Path

from probe_llm_chat.config import load_probe_config, resolve_storage_dir


def test_load_probe_config_from_pyproject(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        "\n".join(
            [
                "[tool.probe]",
                'default_model = "qwen3:4b"',
                'runs_dir = "runs"',
                'interactive_runs_dir = "runs/interactive"',
                'characterizations_dir = "characterizations"',
                "save_runs = true",
                "save_interactive = true",
                "chat_timeout_seconds = 120",
                "response_prefix = true",
                "chat_response_prefix = false",
                'color_output = "always"',
                'assistant_color = "green"',
                'verbosity = "debug"',
            ]
        ),
        encoding="utf-8",
    )

    config = load_probe_config(tmp_path)

    assert config.default_model == "qwen3:4b"
    assert config.runs_dir == Path("runs")
    assert config.interactive_runs_dir == Path("runs/interactive")
    assert config.characterizations_dir == Path("characterizations")
    assert config.save_runs is True
    assert config.save_interactive is True
    assert config.chat_timeout_seconds == 120
    assert config.response_prefix is True
    assert config.chat_response_prefix is False
    assert config.color_output == "always"
    assert config.assistant_color == "green"
    assert config.verbosity == "debug"


def test_local_config_overrides_pyproject(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[tool.probe]\ndefault_model = "demo"\nsave_runs = true\nsave_interactive = true\n',
        encoding="utf-8",
    )
    local = tmp_path / "probe.local.toml"
    local.write_text(
        'default_model = "local"\nsave_runs = false\nsave_interactive = false\n',
        encoding="utf-8",
    )

    config = load_probe_config(tmp_path)

    assert config.default_model == "local"
    assert config.save_runs is False
    assert config.save_interactive is False


def test_resolve_storage_dir_uses_project_root_for_relative_paths(tmp_path: Path) -> None:
    assert resolve_storage_dir(tmp_path, Path("runs/interactive")) == tmp_path / "runs/interactive"
    assert resolve_storage_dir(tmp_path, Path("/tmp/probe-runs")) == Path("/tmp/probe-runs")
