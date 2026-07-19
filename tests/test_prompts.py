from pathlib import Path

from probe_llm_chat.models import Prompt
from probe_llm_chat.prompts import (
    choice_relative_label,
    discover_prompts,
    prompt_body,
    render_choices,
)


def test_discover_front_matter(tmp_path: Path) -> None:
    path = tmp_path / "reasoning" / "sample.md"
    path.parent.mkdir()
    path.write_text(
        "---\ntitle: Exemple\ntags: [reasoning, concise]\nlanguage: fr\n---\n\nBonjour\n",
        encoding="utf-8",
    )

    prompts = discover_prompts(tmp_path)

    assert len(prompts) == 1
    assert prompts[0].title == "Exemple"
    assert prompts[0].tags == ("reasoning", "concise")
    assert prompts[0].language == "fr"
    assert prompt_body(path).strip() == "Bonjour"


def test_render_choices_aligns_titles() -> None:
    prompts = [
        Prompt(
            path=Path("demo/a.md"),
            name="a",
            title="Court",
            tags=(),
            language=None,
        ),
        Prompt(
            path=Path("demo/reasoning/long.md"),
            name="long",
            title="Long",
            tags=("reasoning",),
            language=None,
        ),
    ]

    choices = render_choices(prompts)

    assert choices == [
        "demo/a.md               Court",
        "demo/reasoning/long.md  Long  [reasoning]",
    ]
    assert choice_relative_label(choices[0]) == "demo/a.md"
