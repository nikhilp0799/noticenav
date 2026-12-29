"""Val selection, freezing and test runs of the verified system (decisions 8 and 9).

- **Inputs:** a split's images and Step 3 questions (val and the old test sets from
  Step 3's dataset and simulated set; test_v2 from the dataset and its own simulated set),
  each page's frozen extraction for the pipeline (Step 3 code and cache, unchanged; a miss
  calls the model) and each page's OCR role map.
- **val:** each trace setting runs on every val letter; the Step 3 rule
  (``evals/select.py``) picks the winner on the pooled selection sources, then tau on the
  winner's rows. Written to ``<runs>/val/<pipeline>/selection.json``.
- **freeze:** writes the winners below the marker of ``configs/verify.yaml`` with the hashes
  of everything that decides a result.
- **test:** refused unless frozen and unchanged; the frozen setting, then on test_v2 the
  declared ablations, each once. The ledger (``docs/results/step7_test_runs.jsonl``) gets a
  line when a run starts and finishes; a second run needs a reason. The old Step 3 test sets
  are run too, labelled seen during design, after checking that the single-page baseline
  reproduces Step 3's rows exactly.

Progress messages carry counts and ids, never letter content.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Final

import yaml

from noticewise.data.dataset.build import read_splits
from noticewise.data.dataset.items import NoticeSource
from noticewise.data.dataset.schema import Item, Question
from noticewise.evals.cache import JsonCache
from noticewise.evals.config import EvalConfig
from noticewise.evals.freeze import scorer_sha256
from noticewise.evals.metrics import Row, with_policy
from noticewise.evals.run import ModelPool, load_eval_set, make_extractor, read_rows
from noticewise.evals.select import Candidate, choose, tau_for
from noticewise.verify.config import (
    FROZEN_MARKER,
    Ablation,
    FrozenBlock,
    FrozenPipeline,
    TraceMode,
    VerifyConfig,
    config_sha256,
    split_config_text,
)
from noticewise.verify.fallback import TextFallback
from noticewise.verify.hints import HintTable, hint_table
from noticewise.verify.letters import LetterQuestion, build_letters
from noticewise.verify.metrics import Scored, baseline_row, group_by, summary, verified_row
from noticewise.verify.pages import PageReader, RoleSource, summarize_tagging, tagging_rows
from noticewise.verify.retry import Retrier
from noticewise.verify.schema import AnswerRecord
from noticewise.verify.simulated import read_simulated
from noticewise.verify.verifier import PageInput, Settings, answer_question
from noticewise.vision.pipeline import OcrLlmSettings, PipelineName, Prepared, VlmSettings
from noticewise.vision.runtime import GenOutput
from noticewise.vision.schema import Extraction

LEDGER_FILE: Final = "step7_test_runs.jsonl"
METRICS_DIR: Final = "step7_metrics"
SELECTION_FILE: Final = "selection.json"
CODE_DIR: Final = "src/noticewise/verify"
CODE_EXCLUDE: Final = frozenset({"report.py"})  # the report never decides a result
OLD_SPLITS: Final = ("test", "test_unseen_layout")
TEST_SPLITS: Final = ("test_v2", *OLD_SPLITS)
GROUP_LABELS: Final = {
    "val": "val",
    "v2_seen": "test_v2, layouts A-D and F (fresh notices, seen layouts)",
    "v2_e": "test_v2, layout E (fresh notices; seen during design)",
    "v2_g": "test_v2, layout G (unseen)",
    "old_test": "Step 3 test (seen during design)",
    "old_unseen": "Step 3 unseen layout E (seen during design)",
}
RUN_EVENTS: Final = frozenset({"started", "finished"})
HEADLINE_KEYS: Final = (
    "wrong_deadlines_stated",
    "wrong_deadlines_stated_count",
    "deadline_questions",
    "confidently_wrong",
    "accuracy",
)
Progress = Callable[[str], None]


class VerifyError(Exception):
    """A Step 7 run cannot start or was refused."""


def now() -> str:
    return dt.datetime.now(dt.UTC).replace(microsecond=0).isoformat()


def _dump(obj: Any) -> str:
    return json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


# ------------------------------------------------------------------------- hashes


def code_sha256(root: Path) -> str:
    """The verifier code that decides a result (every module but the report)."""
    digest = hashlib.sha256()
    for path in sorted((root / CODE_DIR).glob("*.py")):
        if path.name in CODE_EXCLUDE:
            continue
        digest.update(path.relative_to(root).as_posix().encode())
        digest.update(b"\0")
        digest.update(path.read_bytes())
    return digest.hexdigest()


def freeze(
    config_file: Path,
    winners: dict[str, FrozenPipeline],
    *,
    eval_cfg: EvalConfig,
    root: Path,
    frozen_at: str | None = None,
) -> FrozenBlock:
    text = config_file.read_text(encoding="utf-8")
    head, tail = split_config_text(text)
    if tail:
        raise VerifyError(
            f"{config_file} is already frozen; delete the block below the marker by hand to "
            "freeze again, and say why in the report"
        )
    block = FrozenBlock(
        config_sha256=config_sha256(text),
        code_sha256=code_sha256(root),
        scorer_sha256=scorer_sha256(root),
        eval_config_sha256=eval_cfg.config_sha256,
        frozen_at=frozen_at or now(),
        ocr_llm=winners.get("ocr_llm"),
        vlm=winners.get("vlm"),
    )
    dumped = yaml.safe_dump(
        {"frozen": block.model_dump(mode="json", exclude_none=True)}, sort_keys=True
    )
    config_file.write_text(f"{head.rstrip()}\n\n{FROZEN_MARKER}\n{dumped}", encoding="utf-8")
    return block


def require_frozen(cfg: VerifyConfig, eval_cfg: EvalConfig, root: Path) -> FrozenBlock:
    block = cfg.frozen
    if block is None:
        raise VerifyError("test runs need frozen settings: run val, then noticewise verify freeze")
    checks = (
        ("configs/verify.yaml", block.config_sha256, cfg.config_sha256),
        ("the verifier code (src/noticewise/verify)", block.code_sha256, code_sha256(root)),
        ("the Step 3 scorer", block.scorer_sha256, scorer_sha256(root)),
        ("configs/eval.yaml", block.eval_config_sha256, eval_cfg.config_sha256),
    )
    for what, frozen, current in checks:
        if frozen != current:
            raise VerifyError(
                f"{what} changed after freezing (hash {current[:12]} != frozen {frozen[:12]}); "
                "test runs use exactly the frozen verifier"
            )
    return block


# ------------------------------------------------------------------------- ledger


def read_ledger(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def _append(path: Path, entry: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, sort_keys=True) + "\n")


def start_test_run(
    ledger: Path,
    *,
    pipeline: str,
    split: str,
    frozen: FrozenBlock,
    runs: list[str],
    models: dict[str, str],
    rerun_reason: str | None,
) -> dict[str, Any]:
    entries = [
        e
        for e in read_ledger(ledger)
        if e["event"] in RUN_EVENTS and (e["pipeline"], e["split"]) == (pipeline, split)
    ]
    finished = [e for e in entries if e["event"] == "finished"]
    if finished and not rerun_reason:
        raise VerifyError(
            f"{pipeline} already ran on {split} ({finished[-1]['time']}); a second test run "
            "needs --rerun-reason, which goes into the ledger and the report"
        )
    last = entries[-1] if entries else None
    entry = {
        "event": "started",
        "time": now(),
        "pipeline": pipeline,
        "split": split,
        "seen_during_design": split in OLD_SPLITS,
        "frozen": frozen.model_dump(mode="json", exclude_none=True),
        "runs": runs,
        "models": models,
        "resumed": last is not None and last["event"] == "started" and not finished,
        "rerun_reason": rerun_reason,
    }
    _append(ledger, entry)
    return entry


def finish_test_run(ledger: Path, started: dict[str, Any], summary_: dict[str, Any]) -> None:
    _append(
        ledger,
        {
            "event": "finished",
            "time": now(),
            "pipeline": started["pipeline"],
            "split": started["split"],
            "summary": summary_,
        },
    )


def record_contact(ledger: Path, *, split: str, what: str, note: str) -> dict[str, Any]:
    """Test data looked at outside a test run (counts only), for a complete record."""
    entry = {
        "event": "test_data_contact",
        "time": now(),
        "pipeline": None,
        "split": split,
        "what": what,
        "note": note,
    }
    _append(ledger, entry)
    return entry


# ------------------------------------------------------------------------- inputs


@dataclass
class SplitData:
    split: str
    items: list[Item]
    questions: dict[str, list[Question]]
    notices: dict[str, NoticeSource]


def load_split(cfg: VerifyConfig, eval_cfg: EvalConfig, split: str, root: Path) -> SplitData:
    if split == "test_v2":
        base = load_eval_set(eval_cfg, split, root, sources=("clean", "real_photo"))
        try:
            sim_items, sim_questions = read_simulated(cfg)
        except FileNotFoundError as exc:
            raise VerifyError(str(exc)) from exc
        items = sorted(
            [*base.items, *(i for i in sim_items if i.split == split)], key=lambda i: i.item_id
        )
        questions = dict(base.questions)
        ids = {i.item_id for i in items}
        for q in sim_questions:
            if q.item_id in ids:
                questions.setdefault(q.item_id, []).append(q)
        data = SplitData(split, items, questions, base.notices)
    else:
        base = load_eval_set(eval_cfg, split, root)
        data = SplitData(split, list(base.items), dict(base.questions), base.notices)
    if not data.items:
        raise VerifyError(f"no images in {split}")
    return data


def group_of(cfg: VerifyConfig, split: str, layout: str) -> str:
    if split == "test_v2":
        if layout in cfg.layout_sets.unseen:
            return "v2_g"
        if layout in cfg.layout_sets.seen_during_design:
            return "v2_e"
        return "v2_seen"
    return {"test": "old_test", "test_unseen_layout": "old_unseen"}.get(split, split)


def frozen_settings(eval_cfg: EvalConfig, pipeline: PipelineName) -> tuple[Any, float]:
    frozen = getattr(eval_cfg.frozen, pipeline, None) if eval_cfg.frozen else None
    if frozen is None:
        raise VerifyError(f"Step 3 has no frozen settings for {pipeline}")
    settings = (
        OcrLlmSettings.model_validate(frozen.settings)
        if pipeline == "ocr_llm"
        else VlmSettings.model_validate(frozen.settings)
    )
    return settings, frozen.tau


@dataclass
class Extracted:
    pipeline: PipelineName
    extractions: dict[str, Extraction]
    prepared: dict[str, Prepared]
    spec: Any
    calls: int = 0
    hits: int = 0
    seconds: float = 0.0


def extract(
    eval_cfg: EvalConfig,
    data: SplitData,
    pipeline: PipelineName,
    root: Path,
    pool: ModelPool,
    progress: Progress | None = None,
) -> Extracted:
    """Every image's frozen Step 3 extraction, through the shared cache."""
    settings, _ = frozen_settings(eval_cfg, pipeline)
    extractor = make_extractor(eval_cfg, settings, root, data.notices)
    cache = JsonCache(eval_cfg.paths.cache / "generations")
    out = Extracted(pipeline, {}, {}, extractor.spec)
    for n, item in enumerate(data.items, start=1):
        prepared = extractor.prepare(item, item.image)

        def generate(prepared: Prepared = prepared) -> dict[str, Any]:
            return pool.get(extractor.spec).generate(prepared.request).to_json()

        key, record, hit = cache.get_or_compute(prepared.key_parts, generate)
        output = GenOutput.from_json(record)
        out.prepared[item.item_id] = prepared
        out.extractions[item.item_id] = extractor.parse(item, prepared, output, key)
        if hit:
            out.hits += 1
        else:
            out.calls += 1
            out.seconds += output.latency_s
            if progress is not None:
                progress(
                    f"{pipeline} {data.split} {n}/{len(data.items)} {item.item_id} "
                    f"{output.latency_s:.1f}s"
                )
    return out


def missing_extractions(
    eval_cfg: EvalConfig, data: SplitData, pipeline: PipelineName, root: Path
) -> list[str]:
    settings, _ = frozen_settings(eval_cfg, pipeline)
    extractor = make_extractor(eval_cfg, settings, root, data.notices)
    cache = JsonCache(eval_cfg.paths.cache / "generations")
    return [
        i.item_id
        for i in data.items
        if cache.get(cache.key(extractor.prepare(i, i.image).key_parts)) is None
    ]


def page_maps(
    reader: PageReader, data: SplitData, source: RoleSource = "cues"
) -> dict[str, tuple[Any, Any]]:
    out = {}
    for item in data.items:
        roles, text = reader.roles(item, source)
        out[item.item_id] = (roles, text.box_to_original)
    return out


def train_hints(eval_cfg: EvalConfig, root: Path) -> HintTable:
    items, sources = read_splits(eval_cfg.paths.dataset, root)
    train = {i.notice_id for i in items if i.split == "train"}
    return hint_table(sources[n].notice for n in sorted(train))


# ------------------------------------------------------------------------- one setting


@dataclass
class RunOutput:
    name: str
    role: str
    settings: dict[str, Any]
    scored: list[Scored]
    records: list[AnswerRecord]
    retry_calls: int = 0
    retry_hits: int = 0
    retry_seconds: float = 0.0
    fallback_calls: int = 0
    fallback_seconds: float = 0.0
    metrics: dict[str, Any] = field(default_factory=dict)


def run_setting(
    name: str,
    role: str,
    cfg: VerifyConfig,
    eval_cfg: EvalConfig,
    data: SplitData,
    letters: Sequence[LetterQuestion],
    extracted: Extracted,
    maps: dict[str, tuple[Any, Any]],
    settings: Settings,
    hints: HintTable,
    pool: ModelPool,
    *,
    baseline_tau: float,
    fallback: TextFallback | None = None,
) -> RunOutput:
    retrier = Retrier(
        extracted.pipeline,
        extracted.prepared,
        pool,
        JsonCache(eval_cfg.paths.cache / "generations"),
        cfg.retry.max_tokens,
        extracted.spec,
    )
    if fallback is not None:
        settings = replace(settings, fallback=fallback)
    scored: list[Scored] = []
    records: list[AnswerRecord] = []
    for lq in letters:
        group = group_of(cfg, data.split, lq.letter.layout)
        pages = [
            PageInput(
                position=n,
                item=item,
                question=lq.per_page[n],
                extraction=extracted.extractions[item.item_id],
                roles=maps[item.item_id][0],
                to_original=maps[item.item_id][1],
            )
            for n, item in enumerate(lq.letter.items)
        ]
        record = answer_question(lq, pages, settings, hints, retrier)
        records.append(record)
        scored.append(baseline_row(lq, extracted.extractions, baseline_tau, group))
        scored.append(verified_row(lq, record, group))
    out = RunOutput(
        name,
        role,
        {
            "trace": settings.trace,
            "tau": settings.tau,
            "retry": settings.retry,
            "conservative_type": settings.conservative_type,
            "fallback": fallback is not None,
        },
        scored,
        records,
        retry_calls=retrier.calls,
        retry_hits=retrier.hits,
        retry_seconds=round(retrier.seconds, 1),
        fallback_calls=0 if fallback is None else fallback.calls,
        fallback_seconds=0.0 if fallback is None else round(fallback.seconds, 1),
    )
    out.metrics = run_metrics(out, eval_cfg)
    return out


def run_metrics(out: RunOutput, eval_cfg: EvalConfig) -> dict[str, Any]:
    sel = eval_cfg.selection
    groups: dict[str, Any] = {}
    for (group, source, page_set, system), rows in group_by(
        out.scored, "group", "source", "page_set", "system"
    ).items():
        node = groups.setdefault(group, {}).setdefault(source, {}).setdefault(page_set, {})
        node[system] = summary(
            rows,
            confident=sel.confident_threshold,
            resamples=sel.bootstrap_resamples,
            seed=sel.bootstrap_seed,
            level=sel.interval,
        )
    return {
        "run": out.name,
        "role": out.role,
        "settings": out.settings,
        "groups": groups,
        "cost": {
            "retry_calls": out.retry_calls,
            "retry_hits": out.retry_hits,
            "retry_seconds": out.retry_seconds,
            "fallback_calls": out.fallback_calls,
            "fallback_seconds": out.fallback_seconds,
            "letters": len({r.letter_id for r in out.records}),
        },
    }


def run_dir(cfg: VerifyConfig, split: str, pipeline: str, name: str) -> Path:
    return cfg.paths.runs / split / pipeline / name


def write_run(cfg: VerifyConfig, split: str, pipeline: str, out: RunOutput) -> Path:
    """Scored rows, answer records (synthetic letters only: evaluation) and metrics."""
    folder = run_dir(cfg, split, pipeline, out.name)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "scored.jsonl").write_text(
        "".join(json.dumps(s.to_json(), sort_keys=True) + "\n" for s in out.scored),
        encoding="utf-8",
    )
    (folder / "records.jsonl").write_text(
        "".join(r.model_dump_json() + "\n" for r in out.records), encoding="utf-8"
    )
    (folder / "metrics.json").write_text(_dump(out.metrics), encoding="utf-8")
    return folder


def read_scored(folder: Path) -> list[Scored]:
    lines = (folder / "scored.jsonl").read_text(encoding="utf-8").splitlines()
    return [Scored.from_json(json.loads(x)) for x in lines]


def read_records(folder: Path) -> list[AnswerRecord]:
    lines = (folder / "records.jsonl").read_text(encoding="utf-8").splitlines()
    return [AnswerRecord.model_validate_json(x) for x in lines]


# ------------------------------------------------------------------------- campaign


@dataclass
class SplitRun:
    data: SplitData
    letters: list[LetterQuestion]
    extracted: Extracted
    maps: dict[str, tuple[Any, Any]]
    reader: PageReader
    hints: HintTable


def prepare(
    cfg: VerifyConfig,
    eval_cfg: EvalConfig,
    split: str,
    pipeline: PipelineName,
    root: Path,
    pool: ModelPool,
    progress: Progress | None = None,
) -> SplitRun:
    data = load_split(cfg, eval_cfg, split, root)
    extracted = extract(eval_cfg, data, pipeline, root, pool, progress)
    reader = PageReader.create(eval_cfg, cfg, root, data.notices)
    maps = page_maps(reader, data)
    letters = build_letters(data.items, data.questions)
    return SplitRun(data, letters, extracted, maps, reader, train_hints(eval_cfg, root))


def run_val(
    cfg: VerifyConfig,
    eval_cfg: EvalConfig,
    pipeline: PipelineName,
    root: Path,
    pool: ModelPool,
    progress: Progress | None = None,
) -> dict[str, Any]:
    p = prepare(cfg, eval_cfg, "val", pipeline, root, pool, progress)
    _, baseline_tau = frozen_settings(eval_cfg, pipeline)
    keep = set(cfg.selection.sources)
    stages = []
    winner: TraceMode = cfg.selection.stages[0].values[0]
    outputs: dict[str, RunOutput] = {}
    for stage in cfg.selection.stages:
        candidates = []
        for value in stage.values:
            name = f"trace_{value}"
            if name not in outputs:
                outputs[name] = run_setting(
                    name,
                    "candidate",
                    cfg,
                    eval_cfg,
                    p.data,
                    p.letters,
                    p.extracted,
                    p.maps,
                    Settings(trace=value),
                    p.hints,
                    pool,
                    baseline_tau=baseline_tau,
                )
                write_run(cfg, "val", pipeline, outputs[name])
                if progress is not None:
                    o = outputs[name]
                    progress(
                        f"val {pipeline} {name}: {o.retry_calls} retry calls, {o.retry_hits} cached"
                    )
            rows = [
                s.row
                for s in outputs[name].scored
                if s.system == "verified" and s.row.source in keep
            ]
            candidates.append(Candidate(name, {"trace": value}, rows, []))
        decision = choose(candidates, eval_cfg.selection)
        stages.append({"knob": stage.knob, **decision})
        winner = next(c.settings["trace"] for c in candidates if c.name == decision["winner"])
    best = outputs[f"trace_{winner}"]
    win_rows = [s.row for s in best.scored if s.system == "verified" and s.row.source in keep]
    tau, note = tau_for(win_rows, eval_cfg.selection)
    selection = {
        "pipeline": pipeline,
        "selection_sources": list(cfg.selection.sources),
        "stages": stages,
        "winner": {"trace": winner},
        "winner_run": best.name,
        "tau": tau,
        "tau_note": note,
        "baseline_tau": baseline_tau,
    }
    folder = cfg.paths.runs / "val" / pipeline
    folder.mkdir(parents=True, exist_ok=True)
    (folder / SELECTION_FILE).write_text(_dump(selection), encoding="utf-8")
    return selection


def read_selection(cfg: VerifyConfig, pipeline: str) -> dict[str, Any]:
    path = cfg.paths.runs / "val" / pipeline / SELECTION_FILE
    if not path.is_file():
        raise VerifyError(f"no val selection for {pipeline}; run noticewise verify run --split val")
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def frozen_winners(cfg: VerifyConfig, pipelines: Sequence[str]) -> dict[str, FrozenPipeline]:
    out = {}
    for p in pipelines:
        sel = read_selection(cfg, p)
        out[p] = FrozenPipeline(
            trace=sel["winner"]["trace"], tau=sel["tau"], tau_note=sel["tau_note"]
        )
    return out


def check_step3_baseline(
    eval_cfg: EvalConfig, pipeline: PipelineName, split: str, scored: Sequence[Scored]
) -> dict[str, int]:
    """The single-page baseline must reproduce the Step 3 main run's rows exactly. Step 3
    stores its rows before the abstention policy, so its frozen tau is applied to them
    first, as the baseline applies it."""
    settings, tau = frozen_settings(eval_cfg, pipeline)
    folder = eval_cfg.paths.runs / split / pipeline / settings.slug()
    try:
        step3 = {r.question_id: with_policy(r, tau) for r in read_rows(folder)}
    except FileNotFoundError as exc:
        raise VerifyError(f"no Step 3 main run in {folder}") from exc
    mine = {
        s.row.question_id: s.row
        for s in scored
        if s.system == "baseline" and s.page_set == "single"
    }

    def same(a: Row, b: Row) -> bool:
        return (a.prediction, a.outcome, a.confidence, a.dangerous) == (
            b.prediction,
            b.outcome,
            b.confidence,
            b.dangerous,
        )

    missing = sorted(step3.keys() - mine.keys())
    differ = sorted(q for q in step3.keys() & mine.keys() if not same(step3[q], mine[q]))
    if missing or differ or len(mine) != len(step3):
        raise VerifyError(
            f"the single-page baseline does not reproduce Step 3 on {split} ({pipeline}): "
            f"{len(missing)} questions missing, {len(differ)} differ, {len(mine)} vs "
            f"{len(step3)} rows"
        )
    return {"questions": len(step3), "identical": len(step3)}


def ablation_settings(main: Settings, name: Ablation) -> tuple[Settings, RoleSource, bool]:
    """(settings, role source, uses the fallback) of one declared ablation."""
    if name == "no_retry":
        return replace(main, retry=False), "cues", False
    if name == "oracle_roles":
        return main, "oracle", False
    if name == "text_fallback":
        return main, "cues", True
    return replace(main, conservative_type=True), "cues", False


def headline(out: RunOutput) -> dict[str, Any]:
    small: dict[str, Any] = {}
    for group, by_source in out.metrics["groups"].items():
        for source, by_set in by_source.items():
            for page_set, systems in by_set.items():
                small[f"{group}/{source}/{page_set}"] = {
                    system: {
                        "wrong_deadlines_stated": s["metrics"]["wrong_deadlines_stated"],
                        "wrong_deadlines_stated_count": s["metrics"][
                            "wrong_deadlines_stated_count"
                        ],
                        "deadline_questions": s["metrics"]["deadline_questions"],
                        "confidently_wrong": s["metrics"]["confidently_wrong"],
                        "accuracy": s["metrics"]["accuracy"],
                    }
                    for system, s in systems.items()
                }
    return small


def run_test(
    cfg: VerifyConfig,
    eval_cfg: EvalConfig,
    pipeline: PipelineName,
    split: str,
    root: Path,
    pool: ModelPool,
    *,
    rerun_reason: str | None = None,
    progress: Progress | None = None,
    only_main: bool = False,
) -> dict[str, Any]:
    if split not in TEST_SPLITS:
        raise VerifyError(f"{split} is not a test split; choose from {list(TEST_SPLITS)}")
    frozen = require_frozen(cfg, eval_cfg, root)
    mine = getattr(frozen, pipeline)
    if mine is None:
        raise VerifyError(f"no frozen verifier settings for {pipeline}")
    main = Settings(trace=mine.trace, tau=mine.tau)
    ablations: tuple[Ablation, ...] = () if (only_main or split != "test_v2") else cfg.ablations
    names = [f"main-trace_{main.trace}", *(f"ablation-{a}" for a in ablations)]
    models = {eval_cfg.models[k].repo: eval_cfg.models[k].revision for k in {cfg.fallback_model}}
    settings_3, baseline_tau = frozen_settings(eval_cfg, pipeline)
    entry = eval_cfg.models[settings_3.model]
    models[entry.repo] = entry.revision
    if split in OLD_SPLITS:  # its Step 3 rows are needed for the check: refuse before starting
        step3 = eval_cfg.paths.runs / split / pipeline / settings_3.slug() / "predictions.jsonl"
        if not step3.is_file():
            raise VerifyError(f"no Step 3 main run in {step3.parent}")
    ledger = cfg.paths.results / LEDGER_FILE
    started = start_test_run(
        ledger,
        pipeline=pipeline,
        split=split,
        frozen=frozen,
        runs=names,
        models=models,
        rerun_reason=rerun_reason,
    )
    p = prepare(cfg, eval_cfg, split, pipeline, root, pool, progress)
    outputs = [
        run_setting(
            names[0],
            "main",
            cfg,
            eval_cfg,
            p.data,
            p.letters,
            p.extracted,
            p.maps,
            main,
            p.hints,
            pool,
            baseline_tau=baseline_tau,
        )
    ]
    check = (
        check_step3_baseline(eval_cfg, pipeline, split, outputs[0].scored)
        if split in OLD_SPLITS
        else None
    )
    for name, ablation in zip(names[1:], ablations, strict=True):
        settings, source, uses_fallback = ablation_settings(main, ablation)
        maps = p.maps if source == "cues" else page_maps(p.reader, p.data, "oracle")
        fallback = (
            TextFallback(
                pool,
                JsonCache(eval_cfg.paths.cache / "generations"),
                eval_cfg.spec(cfg.fallback_model),
                cfg.cues,
            )
            if uses_fallback
            else None
        )
        outputs.append(
            run_setting(
                name,
                f"ablation:{ablation}",
                cfg,
                eval_cfg,
                p.data,
                p.letters,
                p.extracted,
                maps,
                settings,
                p.hints,
                pool,
                baseline_tau=baseline_tau,
                fallback=fallback,
            )
        )
        if progress is not None:
            progress(f"{split} {pipeline} {name}: {outputs[-1].retry_calls} retry calls")
    for out in outputs:
        write_run(cfg, split, pipeline, out)
    result = {
        "extraction": {
            "model_calls": p.extracted.calls,
            "cached": p.extracted.hits,
            "seconds": round(p.extracted.seconds, 1),
        },
        "step3_baseline_check": check,
        "runs": {o.name: o.role for o in outputs},
        "retry_calls": {o.name: o.retry_calls for o in outputs},
        "main": headline(outputs[0]),
    }
    finish_test_run(ledger, started, result)
    folder = cfg.paths.results / METRICS_DIR
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{split}_{pipeline}.json").write_text(
        _dump({o.name: {"role": o.role, **headline(o)} for o in outputs}), encoding="utf-8"
    )
    return result


def val_metrics_file(cfg: VerifyConfig, pipeline: str, selection: dict[str, Any]) -> Path:
    folder = cfg.paths.results / METRICS_DIR
    folder.mkdir(parents=True, exist_ok=True)
    metrics = json.loads(
        (run_dir(cfg, "val", pipeline, selection["winner_run"]) / "metrics.json").read_text(
            encoding="utf-8"
        )
    )
    path = folder / f"val_{pipeline}.json"
    path.write_text(
        _dump(
            {
                "winner": selection["winner_run"],
                "tau": selection["tau"],
                "groups": {
                    f"{group}/{source}/{page_set}": {
                        system: {
                            "wrong_deadlines_stated": s["metrics"]["wrong_deadlines_stated"],
                            "accuracy": s["metrics"]["accuracy"],
                        }
                        for system, s in systems.items()
                    }
                    for group, by_source in metrics["groups"].items()
                    for source, by_set in by_source.items()
                    for page_set, systems in by_set.items()
                },
            }
        ),
        encoding="utf-8",
    )
    return path


# ------------------------------------------------------------------------- cue tagging


def tagging_report(
    cfg: VerifyConfig, eval_cfg: EvalConfig, split: str, root: Path
) -> dict[str, Any]:
    """The cue table's role and deadline-type accuracy on one split, per source (no model).

    test_v2 is refused until both pipelines have finished their test run there: the plan
    reports it after the run, so the tagger is never looked at on test_v2 before.
    """
    if split == "test_v2":
        finished = {
            e["pipeline"]
            for e in read_ledger(cfg.paths.results / LEDGER_FILE)
            if e["event"] == "finished" and e["split"] == "test_v2"
        }
        if finished != {"ocr_llm", "vlm"}:
            raise VerifyError("cue tagging on test_v2 is reported only after both test runs")
    if split == "train":
        items, sources = read_splits(eval_cfg.paths.dataset, root)
        data = SplitData(
            split,
            [i for i in items if i.split == "train" and i.source == "clean"],
            {},
            sources,
        )
    else:
        data = load_split(cfg, eval_cfg, split, root)
    reader = PageReader.create(eval_cfg, cfg, root, data.notices)
    by_source: dict[str, list[dict[str, Any]]] = {}
    for item in data.items:
        if item.source not in ("clean", "simulated"):
            continue
        roles, text = reader.roles(item)
        rows = tagging_rows(item, roles, text, data.notices[item.notice_id].notice)
        by_source.setdefault(item.source, []).extend(rows)
    out = {source: summarize_tagging(rows) for source, rows in sorted(by_source.items())}
    folder = cfg.paths.results / METRICS_DIR
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"cue_tagging_{split}.json").write_text(_dump(out), encoding="utf-8")
    return out
