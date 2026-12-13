from __future__ import annotations

import argparse as argparse
import os
import select
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from noema import (
    CapabilityState,
    ExecutionMetrics,
    ExecutionStatus,
    RenderStyle,
    ResourceCapabilities,
    ResourceDescriptor,
    ResourceError,
    ResourceExecution,
    ResourceRequest,
    ResourceResponse,
    ResourceSession,
    SessionTurn,
    SlashCommand,
    TerminalRenderer,
)
from noema.metrics import format_compact_metrics, format_duration

from probe_llm_chat import __version__, chat_render
from probe_llm_chat.analytics import EXPORT_VIEWS, export_csv, index_runs, write_compare_report
from probe_llm_chat.characterization import run_characterization
from probe_llm_chat.config import ProbeConfig, load_probe_config, resolve_storage_dir
from probe_llm_chat.gitops import diff as git_diff
from probe_llm_chat.gitops import history as git_history
from probe_llm_chat.micro_model import (
    ExperimentCase,
    ProviderResult,
    load_suite,
    run_micro_experiment,
)
from probe_llm_chat.models import Prompt
from probe_llm_chat.ollama import RunResult, generate, list_models, model_details
from probe_llm_chat.prompts import (
    choice_relative_label,
    discover_prompts,
    prompt_body,
    render_choices,
)
from probe_llm_chat.receipt import latest_receipt_path, write_receipt
from probe_llm_chat.selectors import SelectionError, select_item

ANSI_COLORS = {
    "black": "30",
    "red": "31",
    "green": "32",
    "yellow": "33",
    "blue": "34",
    "magenta": "35",
    "cyan": "36",
    "white": "37",
}
ANSI_RESET = "\033[0m"


@dataclass(frozen=True, slots=True)
class ChatMessage:
    role: str
    content: str


def project_root() -> Path:
    configured = os.environ.get("PROBE_HOME")
    return Path(configured).expanduser().resolve() if configured else Path.cwd()


def prompts_root(root: Path) -> Path:
    return root / "prompts"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="probe")
    parser.add_argument("--version", action="version", version=f"probe {__version__}")
    parser.add_argument("--home", type=Path, help="Racine du workspace Probe")
    parser.add_argument("--config", type=Path, help="Fichier de config local Probe")
    sub = parser.add_subparsers(dest="command")

    run = sub.add_parser("run", help="Exécuter un prompt")
    run.add_argument("prompt", nargs="?", help="Nom ou chemin relatif du prompt")
    run.add_argument("--model", help="Modèle Ollama")
    run.add_argument("--input", type=Path, help="Fichier ajouté au prompt")
    run.add_argument("--temperature", type=float)
    run.add_argument(
        "--save",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Sauvegarder la sortie dans runs/",
    )

    ask = sub.add_parser("ask", help="Exécuter le prompt lu sur stdin")
    ask.add_argument("--model", help="Modèle Ollama")
    ask.add_argument("--input", type=Path, help="Fichier ajouté au prompt")
    ask.add_argument("--temperature", type=float)
    ask.add_argument(
        "--save",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Sauvegarder la sortie dans runs/",
    )

    receipts = ask.add_mutually_exclusive_group()
    receipts.add_argument("--receipt", type=Path, help="Reçu JSON local sans conversation")
    receipts.add_argument(
        "--latest-receipt", action="store_true", help="Partager le dernier reçu avec NOEMA"
    )

    chat = sub.add_parser("chat", help="Ouvrir une session de chat")
    chat.add_argument("--model", help="Modèle Ollama")
    chat.add_argument("--temperature", type=float)
    chat.add_argument(
        "--timeout",
        type=int,
        help="Timeout d'inactivité en secondes, 0 pour désactiver",
    )
    chat.add_argument(
        "--save",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Sauvegarder le transcript du chat",
    )
    chat.add_argument("--verbose", action="store_true", help="Afficher les métriques détaillées")

    characterize = sub.add_parser("characterize", help="Exécuter des fixtures d'observation")
    characterize.add_argument("target", help="Fixture ou dossier sous prompts/demo/evaluation")
    characterize.add_argument("--model", help="Modèle Ollama")
    characterize.add_argument("--repeat", type=int, default=1)
    characterize.add_argument("--temperature", type=float)

    experiment = sub.add_parser("experiment", help="Exécuter une suite expérimentale")
    experiment.add_argument(
        "suite",
        choices=["foundation", "foundation-capabilities", "micro-model"],
    )
    experiment.add_argument("--provider", default="ollama", choices=["ollama"])
    experiment.add_argument("--model", help="Modèle Ollama")
    experiment.add_argument("--repeat", type=int)
    experiment.add_argument("--temperature", type=float, default=0.0)
    experiment.add_argument("--timeout", type=int, default=60)
    experiment.add_argument(
        "--closed-output-limit",
        type=int,
        help=(
            "Limite num_predict pour les évaluations fermées; par défaut 16, "
            "ou 512 pour les modèles à raisonnement détectés"
        ),
    )
    experiment.add_argument("--case", action="append", dest="cases", help="Limiter à un cas")
    experiment.add_argument(
        "--category",
        action="append",
        dest="categories",
        help="Limiter à une catégorie",
    )
    experiment.add_argument(
        "--conversation",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Inclure les scénarios conversationnels",
    )

    sub.add_parser("menu", help="Afficher le menu d'actions")
    sub.add_parser("list", help="Lister les prompts")
    sub.add_parser("models", help="Lister les modèles Ollama")
    sub.add_parser("config", help="Afficher la configuration effective")

    index = sub.add_parser("index", help="Indexer des runs Probe dans SQLite")
    index.add_argument("runs_dir", nargs="?", type=Path, default=Path("runs"))
    index.add_argument("--database", type=Path, default=Path("probe.sqlite"))

    export = sub.add_parser("export", help="Exporter des projections analytiques")
    export_sub = export.add_subparsers(dest="export_format")
    export_csv = export_sub.add_parser("csv", help="Exporter les tentatives en CSV")
    export_csv.add_argument("--database", type=Path, default=Path("probe.sqlite"))
    export_csv.add_argument("--output", type=Path, required=True)
    export_csv.add_argument(
        "--view",
        choices=sorted(EXPORT_VIEWS),
        default="attempts",
        help="Vue analytique à exporter",
    )

    compare = sub.add_parser("compare", help="Produire un rapport comparatif Markdown")
    compare.add_argument("--database", type=Path, default=Path("probe.sqlite"))
    compare.add_argument("--output", type=Path)
    compare.add_argument("--model", help="Limiter le rapport à un modèle")
    compare.add_argument(
        "--configs",
        action="store_true",
        help="Inclure le détail par configuration fingerprint",
    )

    edit = sub.add_parser("edit", help="Éditer un prompt")
    edit.add_argument("prompt", nargs="?")

    clone = sub.add_parser("clone", help="Dupliquer un prompt en variante")
    clone.add_argument("prompt", nargs="?")
    clone.add_argument("destination", nargs="?")

    new = sub.add_parser("new", help="Créer un prompt")
    new.add_argument("path", nargs="?")
    new.add_argument("--title")

    history = sub.add_parser("history", help="Historique Git d'un prompt")
    history.add_argument("prompt", nargs="?")

    diff = sub.add_parser("diff", help="Diff Git d'un prompt")
    diff.add_argument("prompt", nargs="?")

    return parser


def resolve_root(value: Path | None) -> Path:
    return value.expanduser().resolve() if value else project_root()


def choose_prompt(root: Path, requested: str | None) -> Prompt:
    prompts = discover_prompts(prompts_root(root))
    if not prompts:
        raise RuntimeError("Aucun prompt trouvé dans prompts/.")
    if requested:
        normalized = requested.removesuffix(".md")
        matches = [
            prompt
            for prompt in prompts
            if prompt.name == normalized
            or prompt.relative_label.removesuffix(".md") == normalized
            or prompt.relative_label == requested
        ]
        if len(matches) == 1:
            return matches[0]
        if not matches:
            raise RuntimeError(f"Prompt introuvable: {requested}")
        raise RuntimeError(f"Nom ambigu: {requested}")

    choices = render_choices(prompts)
    selected = select_item(choices, prompt="Prompt")
    relative = choice_relative_label(selected)
    return next(prompt for prompt in prompts if prompt.relative_label == relative)


def choose_model(requested: str | None, config: ProbeConfig) -> str:
    if requested:
        return requested
    configured = os.environ.get("PROBE_MODEL")
    if configured:
        return configured
    if config.default_model:
        return config.default_model
    models = list_models()
    return select_item(models, prompt="Modèle")


def editor_command() -> list[str]:
    editor = os.environ.get("VISUAL") or os.environ.get("EDITOR") or "nano"
    return editor.split()


def open_editor(path: Path) -> None:
    completed = subprocess.run([*editor_command(), str(path)], check=False)
    if completed.returncode != 0:
        raise RuntimeError(f"L'éditeur a quitté avec le code {completed.returncode}.")


def command_run(root: Path, config: ProbeConfig, args: argparse.Namespace) -> int:
    save = config.save_runs if args.save is None else bool(args.save)
    if args.prompt == "-":
        text = read_stdin_prompt()
        return run_text(
            root=root,
            text=text,
            model=choose_model(args.model, config),
            temperature=args.temperature,
            input_path=args.input,
            save=save,
            runs_dir=config.runs_dir,
            config=config,
            prompt_label="stdin",
            prompt_name="stdin",
        )

    prompt = choose_prompt(root, args.prompt)
    full_path = prompts_root(root) / prompt.path
    text = prompt_body(full_path).rstrip()
    return run_text(
        root=root,
        text=text,
        model=choose_model(args.model, config),
        temperature=args.temperature,
        input_path=args.input,
        save=save,
        runs_dir=config.runs_dir,
        config=config,
        prompt_label=prompt.relative_label,
        prompt_name=prompt.name,
    )


def command_ask(root: Path, config: ProbeConfig, args: argparse.Namespace) -> int:
    save = config.save_runs if args.save is None else bool(args.save)
    text = read_stdin_prompt() if not sys.stdin.isatty() else read_tty_prompt()
    return run_text(
        root=root,
        text=text,
        model=choose_model(args.model, config),
        temperature=args.temperature,
        input_path=args.input,
        save=save,
        runs_dir=config.runs_dir,
        config=config,
        prompt_label="stdin",
        prompt_name="stdin",
        receipt=args.receipt,
        share_latest=args.latest_receipt,
    )


def read_stdin_prompt() -> str:
    text = sys.stdin.read().strip()
    if not text:
        raise RuntimeError("Aucun prompt reçu sur stdin.")
    return text


def read_tty_prompt() -> str:
    print("Prompt (termine avec Ctrl+D):", file=sys.stderr)
    return read_stdin_prompt()


def command_chat(root: Path, config: ProbeConfig, args: argparse.Namespace) -> int:
    model = choose_model(args.model, config)
    timeout = config.chat_timeout_seconds if args.timeout is None else args.timeout
    save = config.save_interactive if args.save is None else bool(args.save)
    verbose = bool(args.verbose) or config.verbosity == "debug"
    options = {"temperature": args.temperature} if args.temperature is not None else None
    started_at = datetime.now().astimezone()
    adapter = ProbeOllamaAdapter(model=model, options=options, config=config)
    renderer = TerminalRenderer(
        app_name="Probe",
        style=RenderStyle(color=config.color_output, response_color=config.assistant_color),
        debug=verbose,
    )

    def on_turn(turn: SessionTurn) -> None:
        if (
            not verbose
            or adapter.last_result is None
            or turn.execution.status is not ExecutionStatus.SUCCEEDED
        ):
            return
        print_run_summary(
            result=adapter.last_result,
            prompt_label="chat",
            started_at=turn.execution.started_at or datetime.now().astimezone(),
            elapsed_s=turn.execution.metrics.wall_duration_s or 0.0,
            saved_path=None,
        )

    exit_reason = "quit"
    try:
        session = ResourceSession(
            adapter=adapter,
            renderer=renderer,
            timeout_seconds=timeout,
            on_turn=on_turn,
        )
        session.commands.register(chat_model_command(adapter=adapter, renderer=renderer))
        exit_reason = session.run(
            read_message=lambda current_timeout: read_noema_chat_message(
                renderer,
                current_timeout,
            )
        )
    except KeyboardInterrupt:
        print("", file=sys.stderr)
        exit_reason = "interrupt"

    saved_path = None
    if save and adapter.messages:
        saved_path = save_chat_run(
            root=root,
            runs_dir=config.interactive_runs_dir,
            messages=adapter.messages,
            model=adapter.model,
            started_at=started_at,
            exit_reason=exit_reason,
        )
    print(
        f"[probe] chat terminé | reason={exit_reason}"
        + (f" | saved={saved_path}" if saved_path else ""),
        file=sys.stderr,
    )
    return 0


@dataclass(slots=True)
class ProbeOllamaAdapter:
    model: str
    options: dict[str, object] | None
    config: ProbeConfig
    messages: list[ChatMessage] = field(default_factory=list)
    last_result: RunResult | None = None

    def descriptor(self) -> ResourceDescriptor:
        return ResourceDescriptor(
            name=self.model,
            kind="llm",
            identifier=self.model,
            provider="Ollama",
            location="local",
            capabilities=ResourceCapabilities(
                {
                    "chat": CapabilityState.SUPPORTED,
                    "streaming": CapabilityState.UNSUPPORTED,
                    "usage_metrics": CapabilityState.SUPPORTED,
                    "cost_metrics": CapabilityState.UNSUPPORTED,
                    "vision": CapabilityState.UNKNOWN,
                    "tools": CapabilityState.UNKNOWN,
                }
            ),
            metadata={"timeout": self.config.chat_timeout_seconds},
        )

    def execute(self, request: ResourceRequest, *, on_event=None) -> ResourceExecution:  # type: ignore[no-untyped-def]
        del on_event
        started_at = datetime.now().astimezone()
        self.messages.append(ChatMessage("user", request.content))
        start = time.perf_counter()
        try:
            result = generate(
                model=self.model,
                prompt=render_chat_prompt(self.messages),
                options=self.options,
            )
        except RuntimeError as exc:
            elapsed_s = time.perf_counter() - start
            error = ResourceError(
                code="provider_error",
                user_message=str(exc),
                technical_detail=repr(exc),
                retryable=True,
            )
            return ResourceExecution(
                resource=self.descriptor(),
                request=request,
                status=ExecutionStatus.FAILED,
                error=error,
                metrics=ExecutionMetrics(wall_duration_s=elapsed_s),
                started_at=started_at,
                ended_at=datetime.now().astimezone(),
            )
        elapsed_s = time.perf_counter() - start
        self.last_result = result
        self.model = result.model
        self.messages.append(ChatMessage("assistant", result.response))
        return ResourceExecution(
            resource=self.descriptor(),
            request=request,
            status=ExecutionStatus.SUCCEEDED,
            response=ResourceResponse(
                content=format_model_response(
                    result.response,
                    result.model,
                    chat_response_config(self.config),
                )
            ),
            metrics=ollama_metrics(result, elapsed_s),
            started_at=started_at,
            ended_at=datetime.now().astimezone(),
        )


def chat_model_command(
    *,
    adapter: ProbeOllamaAdapter,
    renderer: TerminalRenderer,
) -> SlashCommand:
    return SlashCommand(
        "/model",
        "affiche le modèle courant",
        lambda: renderer.print(renderer.render_system(adapter.model)),
    )


def ollama_metrics(result: RunResult, elapsed_s: float) -> ExecutionMetrics:
    return ExecutionMetrics(
        wall_duration_s=elapsed_s,
        provider_duration_s=(
            result.total_duration_ns / 1_000_000_000
            if result.total_duration_ns is not None
            else None
        ),
        output_tokens=result.eval_count,
        tokens_per_second=result.tokens_per_second,
    )


def read_noema_chat_message(renderer: TerminalRenderer, timeout: int) -> str | None:
    renderer.print(renderer.render_prompt(), end="")
    if timeout > 0:
        ready, _, _ = select.select([sys.stdin], [], [], timeout)
        if not ready:
            return None
    line = sys.stdin.readline()
    if line == "":
        return None
    return line.strip()


def read_chat_message(timeout: int) -> str | None:
    print(chat_render.user_prompt(), end="", flush=True)
    if timeout > 0:
        ready, _, _ = select.select([sys.stdin], [], [], timeout)
        if not ready:
            return None
    line = sys.stdin.readline()
    if line == "":
        return None
    return line.strip()


def render_chat_prompt(messages: list[ChatMessage]) -> str:
    lines = [
        "Tu es un assistant conversationnel utile, concis et naturel.",
        "Continue la conversation en tenant compte de l'historique.",
        "",
    ]
    for message in messages:
        label = "Utilisateur" if message.role == "user" else "Assistant"
        lines.append(f"{label}: {message.content}")
    lines.append("Assistant:")
    return "\n".join(lines)


def format_timeout(timeout: int) -> str:
    return "off" if timeout == 0 else format_seconds(float(timeout))


def print_chat_header(*, model: str, timeout: int) -> None:
    print(chat_render.header(model=model, timeout=format_timeout(timeout)))


def print_chat_help() -> None:
    print(chat_render.help_text())


def format_brief_metrics(result: RunResult, elapsed_s: float) -> str:
    return format_compact_metrics(ollama_metrics(result, elapsed_s))


def chat_response_config(config: ProbeConfig) -> ProbeConfig:
    return ProbeConfig(
        default_model=config.default_model,
        runs_dir=config.runs_dir,
        interactive_runs_dir=config.interactive_runs_dir,
        characterizations_dir=config.characterizations_dir,
        save_runs=config.save_runs,
        save_interactive=config.save_interactive,
        chat_timeout_seconds=config.chat_timeout_seconds,
        response_prefix=config.chat_response_prefix,
        chat_response_prefix=config.chat_response_prefix,
        color_output=config.color_output,
        assistant_color=config.assistant_color,
        verbosity=config.verbosity,
    )


def append_input_file(text: str, input_path: Path | None) -> str:
    if input_path is None:
        return text
    resolved = input_path.expanduser()
    if not resolved.is_file():
        raise RuntimeError(f"Fichier introuvable: {resolved}")
    return f"{text.rstrip()}\n\n---\n\nCONTENU FOURNI :\n{resolved.read_text(encoding='utf-8')}"


def run_text(
    *,
    root: Path,
    text: str,
    model: str,
    temperature: float | None,
    input_path: Path | None,
    save: bool,
    runs_dir: Path,
    config: ProbeConfig,
    prompt_label: str,
    prompt_name: str,
    receipt: Path | None = None,
    share_latest: bool = False,
) -> int:
    if share_latest:
        receipt = latest_receipt_path()
    elif receipt is not None:
        receipt = receipt.expanduser()
        if receipt.exists() or receipt.is_symlink() or not receipt.parent.is_dir():
            raise RuntimeError("Reçu : le fichier doit être nouveau et son dossier doit exister.")
    full_text = append_input_file(text, input_path)
    options = {"temperature": temperature} if temperature is not None else None
    started_at = datetime.now().astimezone()
    start = time.perf_counter()
    try:
        result = generate(model=model, prompt=full_text, options=options)
    except (RuntimeError, ValueError, OSError, KeyboardInterrupt) as exc:
        elapsed_s = time.perf_counter() - start
        ended_at = datetime.now().astimezone()
        if receipt is not None:
            try:
                write_receipt(
                    receipt,
                    requested_model=model,
                    result=None,
                    started_at=started_at,
                    ended_at=ended_at,
                    elapsed_s=elapsed_s,
                    failure="interrupted" if isinstance(exc, KeyboardInterrupt) else "failed",
                    replace_latest=share_latest,
                )
            except OSError:
                print("[probe] impossible d'écrire le reçu.", file=sys.stderr)
        raise
    elapsed_s = time.perf_counter() - start
    ended_at = datetime.now().astimezone()
    receipt_failed = False
    if receipt is not None:
        try:
            write_receipt(
                receipt,
                requested_model=model,
                result=result,
                started_at=started_at,
                ended_at=ended_at,
                elapsed_s=elapsed_s,
                replace_latest=share_latest,
            )
        except OSError:
            receipt_failed = True
            print("[probe] impossible d'écrire le reçu.", file=sys.stderr)
        else:
            if share_latest:
                print("[probe] dernier reçu partagé avec NOEMA.", file=sys.stderr)
            else:
                print(f"[probe] reçu : {receipt}", file=sys.stderr)
    print(format_model_response(result.response, result.model, config))

    saved_path: Path | None = None
    if save:
        saved_path = save_run(
            root,
            runs_dir,
            prompt_label,
            prompt_name,
            result.response,
            result.model,
        )
    print_run_summary(
        result=result,
        prompt_label=prompt_label,
        started_at=started_at,
        elapsed_s=elapsed_s,
        saved_path=saved_path,
    )
    return 1 if receipt_failed else 0


def format_model_response(response: str, model: str, config: ProbeConfig) -> str:
    text = response.rstrip()
    if not config.response_prefix:
        return apply_response_color(text, config)

    prefix = f"{model}> "
    lines = text.splitlines() or [""]
    rendered = [f"{prefix}{lines[0]}"]
    rendered.extend(f"{' ' * len(prefix)}{line}" for line in lines[1:])
    return apply_response_color("\n".join(rendered), config)


def apply_response_color(text: str, config: ProbeConfig) -> str:
    if not should_color(config):
        return text
    code = ANSI_COLORS.get(config.assistant_color)
    if code is None:
        return text
    return f"\033[{code}m{text}{ANSI_RESET}"


def should_color(config: ProbeConfig) -> bool:
    if config.color_output == "always":
        return True
    if config.color_output == "never":
        return False
    return sys.stdout.isatty()


def print_run_summary(
    *,
    result: RunResult,
    prompt_label: str,
    started_at: datetime,
    elapsed_s: float,
    saved_path: Path | None,
) -> None:
    parts = [
        f"model={result.model}",
        f"prompt={prompt_label}",
        f"started={started_at.strftime('%Y-%m-%d %H:%M:%S %Z')}",
        f"wall={format_seconds(elapsed_s)}",
    ]
    if result.total_duration_ns is not None:
        parts.append(f"ollama={format_ns(result.total_duration_ns)}")
    if result.eval_count is not None:
        parts.append(f"tokens={result.eval_count}")
    if result.tokens_per_second is not None:
        parts.append(f"speed={result.tokens_per_second:.2f} tok/s")
    if saved_path is not None:
        parts.append(f"saved={saved_path}")
    print(f"\n[probe] {' | '.join(parts)}", file=sys.stderr)


def format_ns(value: int) -> str:
    return format_seconds(value / 1_000_000_000)


def format_seconds(value: float) -> str:
    return format_duration(value)


def save_run(
    root: Path,
    runs_dir: Path,
    prompt_label: str,
    prompt_name: str,
    response: str,
    model: str,
) -> Path:
    runs = resolve_storage_dir(root, runs_dir)
    runs.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    safe_model = model.replace(":", "-").replace("/", "-")
    path = runs / f"{timestamp}--{prompt_name}--{safe_model}.md"
    path.write_text(
        "\n".join(
            [
                "---",
                f"prompt: {prompt_label}",
                f"model: {model}",
                f"created_at: {timestamp}",
                "---",
                "",
                response.rstrip(),
                "",
            ]
        ),
        encoding="utf-8",
    )
    print(f"[probe] sortie enregistrée: {path}", file=sys.stderr)
    return path


def save_chat_run(
    *,
    root: Path,
    runs_dir: Path,
    messages: list[ChatMessage],
    model: str,
    started_at: datetime,
    exit_reason: str,
) -> Path:
    runs = resolve_storage_dir(root, runs_dir)
    runs.mkdir(parents=True, exist_ok=True)
    timestamp = started_at.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    safe_model = model.replace(":", "-").replace("/", "-")
    path = runs / f"{timestamp}--chat--{safe_model}.md"
    body: list[str] = [
        "---",
        "prompt: chat",
        f"model: {model}",
        f"created_at: {timestamp}",
        f"exit_reason: {exit_reason}",
        "---",
        "",
    ]
    for message in messages:
        heading = "Utilisateur" if message.role == "user" else "Assistant"
        body.extend([f"## {heading}", "", message.content.rstrip(), ""])
    path.write_text("\n".join(body), encoding="utf-8")
    return path


def command_list(root: Path) -> int:
    for prompt in discover_prompts(prompts_root(root)):
        tags = f" [{', '.join(prompt.tags)}]" if prompt.tags else ""
        print(f"{prompt.relative_label}\t{prompt.title}{tags}")
    return 0


def command_models() -> int:
    for model in list_models():
        print(model)
    return 0


def command_config(root: Path, config: ProbeConfig) -> int:
    print(f"root: {root}")
    print(f"runs_dir: {resolve_storage_dir(root, config.runs_dir)}")
    print(f"interactive_runs_dir: {resolve_storage_dir(root, config.interactive_runs_dir)}")
    print(f"characterizations_dir: {resolve_storage_dir(root, config.characterizations_dir)}")
    print(f"save_runs: {str(config.save_runs).lower()}")
    print(f"save_interactive: {str(config.save_interactive).lower()}")
    print(f"chat_timeout_seconds: {config.chat_timeout_seconds}")
    print(f"response_prefix: {str(config.response_prefix).lower()}")
    print(f"chat_response_prefix: {str(config.chat_response_prefix).lower()}")
    print(f"color_output: {config.color_output}")
    print(f"assistant_color: {config.assistant_color}")
    print(f"default_model: {config.default_model or ''}")
    print(f"verbosity: {config.verbosity}")
    return 0


def command_characterize(root: Path, config: ProbeConfig, args: argparse.Namespace) -> int:
    model = choose_model(args.model, config)
    campaign = run_characterization(
        root=root,
        prompts_root=prompts_root(root),
        output_root=resolve_storage_dir(root, config.characterizations_dir),
        target=args.target,
        model=model,
        repeat=args.repeat,
        temperature=args.temperature,
    )
    print(f"[probe] characterization campaign: {campaign.path}")
    print(f"[probe] executions: {len(campaign.observations)}")
    print(f"[probe] summary: {campaign.path / 'summary.md'}")
    return 0


def command_experiment(root: Path, config: ProbeConfig, args: argparse.Namespace) -> int:
    suite = load_suite(root, args.suite)
    model = args.model or suite.default_model
    model_identity = ollama_model_identity(model) if args.provider == "ollama" else None
    closed_output_limit = resolve_closed_output_limit(
        requested=args.closed_output_limit,
        model=model,
        model_identity=model_identity,
    )
    repeat = args.repeat if args.repeat is not None else suite.default_repeat
    if repeat < 1:
        raise RuntimeError("--repeat doit être >= 1.")
    base_options = {"temperature": args.temperature}

    def invoke(prompt: str, history: list[str], case: ExperimentCase | None) -> ProviderResult:
        rendered_prompt = render_experiment_prompt(prompt, history)
        options = dict(base_options)
        output_limit = experiment_output_limit(case, closed_output_limit=closed_output_limit)
        if output_limit is not None:
            options["num_predict"] = output_limit
        start = time.perf_counter()
        try:
            result = generate(
                model=model,
                prompt=rendered_prompt,
                options=options,
                timeout_s=float(args.timeout),
            )
        except RuntimeError as exc:
            elapsed_ms = int((time.perf_counter() - start) * 1000)
            return ProviderResult(
                response="",
                model=model,
                wall_duration_ms=elapsed_ms,
                provider_duration_ms=None,
                output_tokens=None,
                tokens_per_second=None,
                error=str(exc),
            )
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        return ProviderResult(
            response=result.response,
            model=result.model,
            wall_duration_ms=elapsed_ms,
            provider_duration_ms=(
                int(result.total_duration_ns / 1_000_000)
                if result.total_duration_ns is not None
                else None
            ),
            output_tokens=result.eval_count,
            tokens_per_second=result.tokens_per_second,
            provider_observation=result.provider_observation,
        )

    run_dir = run_micro_experiment(
        root=root,
        suite=suite,
        output_root=resolve_storage_dir(root, config.runs_dir),
        model=model,
        model_identity=model_identity,
        provider=args.provider,
        repeat=repeat,
        timeout=args.timeout,
        temperature=args.temperature,
        generation_options={
            "temperature": args.temperature,
            "closed_output_limit": closed_output_limit,
            "closed_output_limit_source": (
                "cli" if args.closed_output_limit is not None else "auto"
            ),
            "closed_output_evaluators": ["exact_match", "one_of", "integer_match"],
        },
        invoke=invoke,
        include_conversation=bool(args.conversation),
        case_ids=set(args.cases) if args.cases else None,
        categories=set(args.categories) if args.categories else None,
        output=sys.stdout,
    )
    print(f"[probe] experiment: {run_dir.path}", flush=True)
    print(f"[probe] results: {run_dir.results_path}", flush=True)
    print(f"[probe] report: {run_dir.report_path}", flush=True)
    return 130 if run_dir.status == "interrupted" else 0


def command_index(root: Path, args: argparse.Namespace) -> int:
    runs_dir = resolve_storage_dir(root, args.runs_dir)
    database = resolve_storage_dir(root, args.database)
    summary = index_runs(runs_dir, database)
    print(f"[probe] analytical index: {database}")
    print(f"[probe] discovered runs: {summary.discovered}")
    print(f"[probe] imported runs: {summary.imported}")
    print(f"[probe] skipped runs: {summary.skipped}")
    for issue in summary.issues:
        print(f"[probe] skipped: {issue}")
    return 0


def command_export(root: Path, args: argparse.Namespace) -> int:
    if args.export_format != "csv":
        raise RuntimeError("Format d'export inconnu.")
    database = resolve_storage_dir(root, args.database)
    output = resolve_storage_dir(root, args.output)
    row_count = export_csv(database, output, view=args.view)
    print(f"[probe] csv: {output}")
    print(f"[probe] exported rows: {row_count}")
    return 0


def command_compare(root: Path, args: argparse.Namespace) -> int:
    database = resolve_storage_dir(root, args.database)
    output = resolve_storage_dir(root, args.output) if args.output else None
    markdown = write_compare_report(
        database,
        output,
        model=args.model,
        configs=bool(args.configs),
    )
    if output is None:
        print(markdown, end="")
    else:
        print(f"[probe] comparison report: {output}")
    return 0


def ollama_model_identity(model: str) -> dict[str, object] | None:
    details = model_details(model)
    if details is None:
        return None
    return {
        "model_requested": model,
        "details": details,
    }


def resolve_closed_output_limit(
    *,
    requested: int | None,
    model: str,
    model_identity: dict[str, object] | None,
) -> int:
    if requested is not None:
        if requested < 1:
            raise RuntimeError("--closed-output-limit doit être >= 1.")
        return requested
    return 512 if is_reasoning_model(model, model_identity) else 16


def is_reasoning_model(model: str, model_identity: dict[str, object] | None) -> bool:
    candidates = [model.casefold()]
    if model_identity:
        candidates.append(str(model_identity).casefold())
    text = " ".join(candidates)
    return any(marker in text for marker in ["deepseek-r1", "qwen3", "reasoning", "thinking"])


def experiment_output_limit(
    case: ExperimentCase | None,
    *,
    closed_output_limit: int = 16,
) -> int | None:
    if case is None:
        return closed_output_limit
    configured = case.evaluation.get("max_output_tokens")
    if isinstance(configured, int) and configured > 0:
        return configured
    evaluator = str(case.evaluation.get("type", ""))
    if evaluator in {"exact_match", "one_of", "integer_match"}:
        return closed_output_limit
    return None


def render_experiment_prompt(prompt: str, history: list[str]) -> str:
    if not history:
        return prompt
    return "\n".join(
        [
            "Tu participes à une session de test. Réponds à la dernière demande.",
            "Respecte strictement le format demandé.",
            "",
            *history,
            f"Utilisateur: {prompt}",
            "Assistant:",
        ]
    )


def command_edit(root: Path, requested: str | None) -> int:
    prompt = choose_prompt(root, requested)
    open_editor(prompts_root(root) / prompt.path)
    return 0


def normalize_prompt_path(value: str) -> Path:
    path = Path(value)
    return path if path.suffix == ".md" else path.with_suffix(".md")


def normalize_new_prompt_path(value: str) -> Path:
    path = normalize_prompt_path(value)
    return path if len(path.parts) > 1 else Path("myprompts") / path


def ensure_inside(root: Path, relative: Path) -> Path:
    destination = (root / relative).resolve()
    if not destination.is_relative_to(root.resolve()):
        raise RuntimeError("Le chemin doit rester dans le dossier prompts/.")
    return destination


def command_clone(root: Path, requested: str | None, destination: str | None) -> int:
    prompt = choose_prompt(root, requested)
    source = prompts_root(root) / prompt.path
    if not destination:
        destination = input("Nouvelle variante (chemin relatif): ").strip()
    if not destination:
        raise RuntimeError("Destination manquante.")
    target = ensure_inside(prompts_root(root), normalize_prompt_path(destination))
    if target.exists():
        raise RuntimeError(f"La destination existe déjà: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
    print(target.relative_to(root))
    open_editor(target)
    return 0


def command_new(root: Path, path_value: str | None, title: str | None) -> int:
    if not path_value:
        path_value = input("Nouveau prompt (chemin relatif): ").strip()
    if not path_value:
        raise RuntimeError("Chemin manquant.")
    relative = normalize_new_prompt_path(path_value)
    target = ensure_inside(prompts_root(root), relative)
    if target.exists():
        raise RuntimeError(f"Le prompt existe déjà: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    resolved_title = title or target.stem.replace("-", " ").title()
    target.write_text(
        f"---\ntitle: {resolved_title}\ntags: []\nlanguage: fr\n---\n\n",
        encoding="utf-8",
    )
    print(target.relative_to(root))
    open_editor(target)
    return 0


def command_history(root: Path, requested: str | None) -> int:
    prompt = choose_prompt(root, requested)
    print(git_history(root, prompts_root(root).relative_to(root) / prompt.path), end="")
    return 0


def command_diff(root: Path, requested: str | None) -> int:
    prompt = choose_prompt(root, requested)
    print(git_diff(root, prompts_root(root).relative_to(root) / prompt.path), end="")
    return 0


def interactive(root: Path, config: ProbeConfig) -> int:
    actions = {
        "chat\tSession conversationnelle": "chat",
        "ask\tPrompt libre depuis le terminal": "ask",
        "run\tExecuter un prompt enregistre": "run",
        "list\tLister les prompts": "list",
        "new\tCreer un prompt personnel": "new",
        "edit\tEditer un prompt": "edit",
        "clone\tDupliquer un prompt": "clone",
        "models\tLister les modeles Ollama": "models",
        "config\tAfficher la configuration": "config",
        "characterize\tExecuter une characterization campaign": "characterize",
        "experiment\tExecuter la suite foundation": "experiment",
        "history\tHistorique Git d'un prompt": "history",
        "diff\tDiff Git d'un prompt": "diff",
    }
    selected = select_item(
        list(actions),
        prompt="Action",
    )
    action = actions[selected]
    namespace = argparse.Namespace(
        prompt=None,
        model=None,
        input=None,
        temperature=None,
        timeout=None,
        save=None,
        verbose=False,
        runs_dir=config.interactive_runs_dir,
        receipt=None,
        latest_receipt=False,
    )
    if action == "ask":
        return command_ask(root, interactive_config(config), namespace)
    if action == "chat":
        return command_chat(root, config, namespace)
    if action == "run":
        return command_run(root, interactive_config(config), namespace)
    if action == "edit":
        return command_edit(root, None)
    if action == "clone":
        return command_clone(root, None, None)
    if action == "new":
        return command_new(root, None, None)
    if action == "list":
        return command_list(root)
    if action == "models":
        return command_models()
    if action == "config":
        return command_config(root, config)
    if action == "characterize":
        namespace = argparse.Namespace(
            target="demo/evaluation",
            model=None,
            repeat=1,
            temperature=None,
        )
        return command_characterize(root, config, namespace)
    if action == "experiment":
        namespace = argparse.Namespace(
            suite="foundation",
            provider="ollama",
            model=None,
            repeat=None,
            temperature=0.0,
            timeout=60,
            closed_output_limit=None,
            cases=None,
            categories=None,
            conversation=True,
        )
        return command_experiment(root, config, namespace)
    if action == "history":
        return command_history(root, None)
    return command_diff(root, None)


def interactive_config(config: ProbeConfig) -> ProbeConfig:
    return ProbeConfig(
        default_model=config.default_model,
        runs_dir=config.interactive_runs_dir,
        interactive_runs_dir=config.interactive_runs_dir,
        characterizations_dir=config.characterizations_dir,
        save_runs=config.save_interactive,
        save_interactive=config.save_interactive,
        chat_timeout_seconds=config.chat_timeout_seconds,
        response_prefix=config.response_prefix,
        chat_response_prefix=config.chat_response_prefix,
        color_output=config.color_output,
        assistant_color=config.assistant_color,
        verbosity=config.verbosity,
    )


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    root = resolve_root(args.home)
    config = load_probe_config(root, args.config)
    try:
        if args.command is None:
            chat_args = argparse.Namespace(
                model=None,
                temperature=None,
                timeout=None,
                save=None,
                verbose=False,
            )
            return command_chat(root, config, chat_args)
        if args.command == "menu":
            return interactive(root, config)
        if args.command == "run":
            return command_run(root, config, args)
        if args.command == "ask":
            return command_ask(root, config, args)
        if args.command == "chat":
            return command_chat(root, config, args)
        if args.command == "characterize":
            return command_characterize(root, config, args)
        if args.command == "experiment":
            return command_experiment(root, config, args)
        if args.command == "index":
            return command_index(root, args)
        if args.command == "export":
            return command_export(root, args)
        if args.command == "compare":
            return command_compare(root, args)
        if args.command == "list":
            return command_list(root)
        if args.command == "models":
            return command_models()
        if args.command == "config":
            return command_config(root, config)
        if args.command == "edit":
            return command_edit(root, args.prompt)
        if args.command == "clone":
            return command_clone(root, args.prompt, args.destination)
        if args.command == "new":
            return command_new(root, args.path, args.title)
        if args.command == "history":
            return command_history(root, args.prompt)
        if args.command == "diff":
            return command_diff(root, args.prompt)
        parser.error(f"Commande inconnue: {args.command}")
    except (RuntimeError, SelectionError) as exc:
        print(f"probe: {exc}", file=sys.stderr)
        return 1
    return 0
