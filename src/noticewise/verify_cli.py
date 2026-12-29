"""``noticewise verify``: Step 7 page-aware answering and the source verifier.

Heavy imports happen inside the commands. Real models load through
``eval_cli.generator_factory`` (tests replace it with a fake); ``--cache-only`` stands in a
factory that refuses every model, so a cache miss stops the run.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Literal

import typer

from noticewise import eval_cli
from noticewise.config import ConfigError, find_project_root
from noticewise.eval_cli import MODELS_HINT

if TYPE_CHECKING:
    from noticewise.evals.config import EvalConfig
    from noticewise.verify.config import VerifyConfig

verify_app = typer.Typer(
    help="Verify answers against the page and answer from every page (Step 7).",
    no_args_is_help=True,
)

PipelineOpt = Literal["ocr_llm", "vlm"]
SplitOpt = Literal["val", "test_v2", "test", "unseen"]
SPLITS = {"val": "val", "test_v2": "test_v2", "test": "test", "unseen": "test_unseen_layout"}
ConfigOpt = Annotated[
    Path | None,
    typer.Option("--config", "-c", dir_okay=False, help="Defaults to configs/verify.yaml."),
]


def _fail(exc: Exception) -> typer.Exit:
    typer.echo(f"error: {exc}", err=True)
    return typer.Exit(code=1)


def _load(config: Path | None) -> tuple[VerifyConfig, EvalConfig, Path]:
    from noticewise.evals.config import load_eval_config
    from noticewise.verify.config import load_verify_config

    root = find_project_root()
    cfg = load_verify_config(config, root=root)
    return cfg, load_eval_config(cfg.eval_config, root=root), root


@verify_app.command("build-simulated")
def build_simulated_cmd(config: ConfigOpt = None) -> None:
    """Simulated photos of every test_v2 clean page (evaluation only)."""
    from noticewise.data.dataset.config import load_dataset_config
    from noticewise.verify.simulated import build_simulated

    try:
        cfg, eval_cfg, root = _load(config)
        manifest = build_simulated(cfg, eval_cfg, load_dataset_config(root=root), root)
    except (ConfigError, ValueError) as exc:
        raise _fail(exc) from exc
    typer.echo(
        f"simulated: {manifest['items']} images, {manifest['questions']} questions "
        f"({manifest['answerable']} answerable) -> {cfg.paths.simulated}"
    )


@verify_app.command("cues")
def cues_cmd(
    split: Annotated[
        Literal["train", "val", "test_v2"], typer.Option("--split", help="train, val or test_v2.")
    ],
    config: ConfigOpt = None,
) -> None:
    """The cue table's tagging accuracy against ground-truth boxes (no model)."""
    from noticewise.verify.campaign import VerifyError, tagging_report

    try:
        cfg, eval_cfg, root = _load(config)
        out = tagging_report(cfg, eval_cfg, split, root)
    except (ConfigError, VerifyError) as exc:
        raise _fail(exc) from exc
    for source, s in out.items():
        typer.echo(
            f"{split} {source}: roles {s['roles']['accuracy']} of {s['roles']['n']} "
            f"(unknown {s['roles']['unknown']}); deadline type {s['type']['accuracy']} of "
            f"{s['type']['n']}"
        )


@verify_app.command("run")
def run_cmd(
    pipeline: Annotated[PipelineOpt, typer.Option("--pipeline", help="ocr_llm or vlm.")],
    split: Annotated[SplitOpt, typer.Option("--split", help="val, test_v2, test or unseen.")],
    config: ConfigOpt = None,
    rerun_reason: Annotated[
        str | None, typer.Option("--rerun-reason", help="Required for a second test run.")
    ] = None,
    main_only: Annotated[
        bool, typer.Option("--main-only", help="Test only: skip the declared ablations.")
    ] = False,
    dry_run: Annotated[
        bool,
        typer.Option(
            "--dry-run",
            help="Test only: count the images whose extraction is not cached (each one model "
            "call; retries come on top). Loads no model and writes nothing.",
        ),
    ] = False,
    cache_only: Annotated[
        bool,
        typer.Option("--cache-only", help="Val only: fail instead of loading a model."),
    ] = False,
) -> None:
    """Val: the trace knob and tau. test_v2, test, unseen: the frozen verifier."""
    from noticewise.evals.run import EvalError, ModelPool
    from noticewise.verify.campaign import (
        VerifyError,
        load_split,
        missing_extractions,
        require_frozen,
        run_test,
        run_val,
        val_metrics_file,
    )
    from noticewise.vision.runtime import ModelsUnavailableError

    name = SPLITS[split]
    try:
        cfg, eval_cfg, root = _load(config)
        if dry_run:
            if split == "val":
                raise VerifyError("--dry-run is for test runs; use --cache-only on val")
            require_frozen(cfg, eval_cfg, root)
            data = load_split(cfg, eval_cfg, name, root)
            missing = missing_extractions(eval_cfg, data, pipeline, root)
            typer.echo(f"{pipeline} {name}: {len(data.items)} images, {len(missing)} not cached")
            return
        if cache_only and split != "val":
            raise VerifyError("--cache-only is for val; check a test run with --dry-run")
        factory = eval_cli.cache_only_factory if cache_only else eval_cli.generator_factory()
        pool = ModelPool(factory)
        if split == "val":
            selection = run_val(cfg, eval_cfg, pipeline, root, pool, typer.echo)
            val_metrics_file(cfg, pipeline, selection)
            typer.echo(
                f"val winner: {selection['winner_run']}; tau {selection['tau']} "
                f"({selection['tau_note']})"
            )
            return
        summary = run_test(
            cfg,
            eval_cfg,
            pipeline,
            name,
            root,
            pool,
            rerun_reason=rerun_reason,
            progress=typer.echo,
            only_main=main_only,
        )
        typer.echo(json.dumps(summary["main"], indent=2))
    except (ConfigError, EvalError, VerifyError) as exc:
        raise _fail(exc) from exc
    except ModelsUnavailableError as exc:  # pragma: no cover - Linux without MLX
        raise _fail(ValueError(f"{exc}; {MODELS_HINT}")) from exc


@verify_app.command("freeze")
def freeze_cmd(config: ConfigOpt = None) -> None:
    """Write both pipelines' val winners and tau into configs/verify.yaml."""
    from noticewise.verify.campaign import VerifyError, freeze, frozen_winners
    from noticewise.verify.config import config_path

    try:
        cfg, eval_cfg, root = _load(config)
        block = freeze(
            config_path(root, config),
            frozen_winners(cfg, ("ocr_llm", "vlm")),
            eval_cfg=eval_cfg,
            root=root,
        )
    except (ConfigError, VerifyError) as exc:
        raise _fail(exc) from exc
    typer.echo(f"frozen at {block.frozen_at}; config {block.config_sha256[:12]}")


@verify_app.command("report")
def report_cmd(
    config: ConfigOpt = None,
    crops: Annotated[bool, typer.Option("--crops/--no-crops", help="Write failure crops.")] = True,
) -> None:
    """Rewrite the generated tables of docs/results/step7_page_aware_verifier.md."""
    from noticewise.verify.campaign import VerifyError
    from noticewise.verify.report import REPORT_FILE, render_blocks, update_report

    try:
        cfg, eval_cfg, root = _load(config)
        path = cfg.paths.results / REPORT_FILE
        update_report(path, render_blocks(cfg, eval_cfg, root, crops=crops))
    except (ConfigError, VerifyError) as exc:
        raise _fail(exc) from exc
    typer.echo(f"report: {path}")
