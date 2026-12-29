"""``noticewise verify report``: the generated parts of docs/results/step7_page_aware_verifier.md.

Generated tables sit between ``<!-- BEGIN GENERATED: name -->`` and ``<!-- END GENERATED:
name -->`` markers and are rewritten on every run; the prose around them is never touched.
Rows are never pooled across pipeline, source, set or page set (plan section 4); every
table puts the baseline beside the verified system. This module is not part of the frozen
hash: a report never decides a result.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Final

from noticewise.evals.config import EvalConfig
from noticewise.evals.errors import crop, worst
from noticewise.evals.report import pct, pct_ci, table
from noticewise.verify.campaign import (
    GROUP_LABELS,
    LEDGER_FILE,
    METRICS_DIR,
    SELECTION_FILE,
    read_ledger,
    read_records,
    read_scored,
    run_dir,
)
from noticewise.verify.config import VerifyConfig
from noticewise.verify.metrics import Scored

REPORT_FILE: Final = "step7_page_aware_verifier.md"
ASSETS_DIR: Final = "step7_assets"
PIPELINES: Final = ("ocr_llm", "vlm")
PIPELINE_NAMES: Final = {"ocr_llm": "A: OCR + text model", "vlm": "B: vision-language model"}
SOURCE_LABELS: Final = {
    "clean": "clean",
    "simulated": "simulated photo (synthetic)",
    "real_photo": "real photo, full labels",
    "real_photo_value_only": "real photo, values only",
}
SOURCE_ORDER: Final = ("clean", "simulated", "real_photo", "real_photo_value_only")
PAGE_SETS: Final = {"single": "single page", "all": "all pages"}
V2_GROUPS: Final = ("v2_seen", "v2_e", "v2_g")
OLD: Final = (("test", "old_test"), ("test_unseen_layout", "old_unseen"))
BLOCK_RE: Final = re.compile(
    r"<!-- BEGIN GENERATED: (?P<name>[a-z_0-9]+) -->\n.*?<!-- END GENERATED: (?P=name) -->",
    re.DOTALL,
)
FAILURES: Final = 20


def _json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def _runs(cfg: VerifyConfig, split: str, pipeline: str) -> dict[str, dict[str, Any]]:
    folder = cfg.paths.runs / split / pipeline
    out = {}
    if folder.is_dir():
        for sub in sorted(folder.iterdir()):
            m = _json(sub / "metrics.json")
            if m is not None:
                out[sub.name] = m
    return out


def _main(cfg: VerifyConfig, split: str, pipeline: str) -> dict[str, Any] | None:
    return next((m for m in _runs(cfg, split, pipeline).values() if m["role"] == "main"), None)


def _empty(cfg: VerifyConfig, split: str) -> str:
    ran = any(_main(cfg, split, p) for p in PIPELINES)
    return "No letters of this set in the run.\n" if ran else "Not run yet.\n"


def _cell(s: dict[str, Any] | None, name: str) -> str:
    if s is None:
        return "-"
    return pct_ci(s["intervals"][name])


def _count(s: dict[str, Any] | None) -> str:
    if s is None:
        return "-"
    m = s["metrics"]
    return f"{m['wrong_deadlines_stated_count']} / {m['deadline_questions']}"


def _confident(s: dict[str, Any] | None) -> str:
    if s is None:
        return "-"
    m = s["metrics"]
    return str(round((m["confidently_wrong"] or 0) * m["deadline_questions"]))


def comparison_rows(metrics: dict[str, Any], group: str, pipeline: str) -> list[list[str]]:
    rows = []
    by_source = metrics["groups"].get(group, {})
    for source in SOURCE_ORDER:
        for page_set in ("single", "all"):
            systems = by_source.get(source, {}).get(page_set)
            if not systems:
                continue
            b, v = systems.get("baseline"), systems.get("verified")
            rows.append(
                [
                    PIPELINE_NAMES[pipeline],
                    SOURCE_LABELS.get(source, source),
                    PAGE_SETS[page_set],
                    f"{_cell(b, 'wrong_deadlines_stated')} ({_count(b)})",
                    f"{_cell(v, 'wrong_deadlines_stated')} ({_count(v)})",
                    f"{_confident(b)} → {_confident(v)}",
                    f"{pct(b['metrics']['deadline_accuracy']) if b else '-'} → "
                    f"{pct(v['metrics']['deadline_accuracy']) if v else '-'}",
                    f"{pct(b['metrics']['accuracy']) if b else '-'} → "
                    f"{pct(v['metrics']['accuracy']) if v else '-'}",
                    str(b["metrics"]["notices"] if b else "-"),
                ]
            )
    return rows


COMPARISON_HEADER: Final = (
    "pipeline",
    "source",
    "pages",
    "wrong deadlines stated: baseline",
    "verified",
    "confidently wrong",
    "deadline accuracy",
    "accuracy",
    "notices",
)


def block_headline(cfg: VerifyConfig) -> str:
    out = []
    for group in V2_GROUPS:
        rows = []
        for pipeline in PIPELINES:
            main = _main(cfg, "test_v2", pipeline)
            if main is not None:
                rows += comparison_rows(main, group, pipeline)
        out.append(f"#### {GROUP_LABELS[group]}\n")
        out.append(table(COMPARISON_HEADER, rows) + "\n" if rows else _empty(cfg, "test_v2"))
    out.append(
        "Wrong deadlines stated: wrong, unsupported or invalid deadline answers over deadline "
        "questions, with a 95 % interval that resamples notices, and the counts. Confidently "
        "wrong: wrong or unsupported deadlines with confidence at least 0.8 (README Step 7 "
        "acceptance: zero). Baselines keep their frozen Step 3 tau (A 0.9, B 0.8); the "
        "verified system its own tau from val. Simulated photos are synthetic and never "
        "pooled with clean pages.\n"
    )
    return "\n".join(out)


def _extras_rows(metrics: dict[str, Any], group: str, pipeline: str) -> list[list[str]]:
    rows = []
    for source in SOURCE_ORDER:
        for page_set in ("single", "all"):
            systems = metrics["groups"].get(group, {}).get(source, {}).get(page_set)
            if not systems:
                continue
            b, v = systems["baseline"], systems["verified"]
            be, ve = b["extras"], v["extras"]
            outcomes = ve["retry_outcomes"]
            rows.append(
                [
                    PIPELINE_NAMES[pipeline],
                    SOURCE_LABELS.get(source, source),
                    PAGE_SETS[page_set],
                    f"{be['cross_role_deadlines']} → {ve['cross_role_deadlines']}",
                    f"{pct(b['metrics']['missed_rate'])} → {pct(v['metrics']['missed_rate'])}",
                    f"{ve['other_page_not_on_pages']} / {ve['other_page_questions']}",
                    f"{ve['hint_ok']} / {ve['hinted']}",
                    ", ".join(f"{k} {n}" for k, n in ve["rejections_by_check"].items()) or "-",
                    f"{ve['retries']} ({outcomes['fixed']} fixed, {outcomes['abstained']} "
                    f"abstained, {outcomes['still_wrong']} still wrong)",
                    str(ve["false_rejections"]),
                    str(ve["conflicts"]),
                ]
            )
    return rows


def block_verifier(cfg: VerifyConfig) -> str:
    out = []
    header = (
        "pipeline",
        "source",
        "pages",
        "cross-role deadlines",
        "missed",
        "other-page: not on pages",
        "hint right",
        "rejections by check",
        "retries",
        "false rejections",
        "conflicts",
    )
    for group in V2_GROUPS:
        rows = []
        for pipeline in PIPELINES:
            main = _main(cfg, "test_v2", pipeline)
            if main is not None:
                rows += _extras_rows(main, group, pipeline)
        out.append(f"#### {GROUP_LABELS[group]}\n")
        out.append(table(header, rows) + "\n" if rows else _empty(cfg, "test_v2"))
    cost = []
    for pipeline in PIPELINES:
        main = _main(cfg, "test_v2", pipeline)
        if main is None:
            continue
        c = main["cost"]
        cost.append(
            [
                PIPELINE_NAMES[pipeline],
                str(c["letters"]),
                str(c["retry_calls"] + c["retry_hits"]),
                str(c["retry_calls"]),
                f"{c['retry_seconds']:.0f} s",
            ]
        )
    out.append("#### Cost of retries on test_v2\n")
    out.append(
        table(["pipeline", "letters", "retries", "model calls", "model time"], cost) + "\n"
        if cost
        else "Not run yet.\n"
    )
    out.append(
        "Cross-role: a stated, not correct deadline equal to a printed date of another role on "
        "the provided pages (the error this work targets). Other-page: questions whose answer "
        "is printed only on pages not provided, and how many the verified system answered "
        '"not on the pages provided"; the hint is right when it names a page that prints the '
        "answer. A false rejection is a first answer that was correct and was rejected, the "
        "verifier's cost. Retries count calls; the same retry shared by letters is one model "
        "call, served from the cache after.\n"
    )
    return "\n".join(out)


def block_selection(cfg: VerifyConfig) -> str:
    out = []
    for pipeline in PIPELINES:
        sel = _json(cfg.paths.runs / "val" / pipeline / SELECTION_FILE)
        out.append(f"#### {PIPELINE_NAMES[pipeline]}\n")
        if sel is None:
            out.append("Not run yet.\n")
            continue
        for stage in sel["stages"]:
            rows = [
                [
                    f"**{name}**" if name == stage["winner"] else name,
                    *(
                        pct_ci(values[c]) if c != "mean_input_tokens" else "-"
                        for c in stage["criteria"]
                    ),
                ]
                for name, values in stage["table"].items()
            ]
            out.append(
                table(["setting", *(c.replace("_", " ") for c in stage["criteria"])], rows) + "\n"
            )
        out.append(f"Winner: {sel['winner_run']}; tau {sel['tau']} ({sel['tau_note']}).\n")
    out.append(
        "Val pools clean pages and simulated photos, single and all-pages letters (the "
        "verified system serves both). The cost criterion has no value here: the verifier "
        "adds no input tokens, so the tie goes to the declared order.\n"
    )
    return "\n".join(out)


def block_val(cfg: VerifyConfig) -> str:
    rows = []
    for pipeline in PIPELINES:
        sel = _json(cfg.paths.runs / "val" / pipeline / SELECTION_FILE)
        if sel is None:
            continue
        m = _json(run_dir(cfg, "val", pipeline, sel["winner_run"]) / "metrics.json")
        if m is not None:
            rows += comparison_rows(m, "val", pipeline)
    if not rows:
        return "Not run yet.\n"
    return (
        table(COMPARISON_HEADER, rows)
        + "\n\nVal, the winning trace setting at tau 0 against the baseline at its frozen "
        "Step 3 tau (A 0.9, B 0.8). Selection saw the verified rows of clean pages and "
        "simulated photos.\n"
    )


def block_tagging(cfg: VerifyConfig) -> str:
    rows = []
    for split in ("train", "val", "test_v2"):
        data = _json(cfg.paths.results / METRICS_DIR / f"cue_tagging_{split}.json")
        if data is None:
            continue
        for source, s in data.items():
            for layout, block in s["roles_by_layout"].items():
                t = s["type_by_layout"].get(layout)
                rows.append(
                    [
                        split,
                        SOURCE_LABELS.get(source, source),
                        layout,
                        str(block["n"]),
                        pct(block["accuracy"]),
                        pct(block["unknown"]),
                        pct(block["wrong"]),
                        f"{pct(t['accuracy'])} of {t['n']}" if t else "-",
                    ]
                )
    if not rows:
        return "Not run yet.\n"
    return (
        table(
            [
                "split",
                "source",
                "layout",
                "values",
                "role right",
                "unknown",
                "wrong role",
                "deadline type right (pages)",
            ],
            rows,
        )
        + "\n\nEvery value the tagger found on a page that overlaps a ground-truth field, "
        "against that field's role. The cue table was written from train pages; val and "
        "test_v2 are reported, never tuned on (test_v2 only after both test runs).\n"
    )


def block_ablations(cfg: VerifyConfig) -> str:
    rows = []
    for pipeline in PIPELINES:
        runs = _runs(cfg, "test_v2", pipeline)
        ordered = sorted(runs.values(), key=lambda m: (m["role"] != "main", m["role"]))
        for m in ordered:
            for group in V2_GROUPS:
                for source in ("clean", "simulated"):
                    systems = m["groups"].get(group, {}).get(source, {}).get("all")
                    if not systems:
                        continue
                    v = systems["verified"]
                    rows.append(
                        [
                            PIPELINE_NAMES[pipeline],
                            m["role"].removeprefix("ablation:"),
                            GROUP_LABELS[group].split(",", 1)[1].strip()
                            if "," in GROUP_LABELS[group]
                            else group,
                            SOURCE_LABELS[source],
                            f"{_cell(v, 'wrong_deadlines_stated')} ({_count(v)})",
                            pct(v["metrics"]["accuracy"]),
                            pct(v["metrics"]["missed_rate"]),
                            str(v["extras"]["false_rejections"]),
                            str(m["cost"]["retry_calls"] + m["cost"]["fallback_calls"]),
                        ]
                    )
    if not rows:
        return "Not run yet.\n"
    return (
        table(
            [
                "pipeline",
                "run",
                "set",
                "source",
                "wrong deadlines stated",
                "accuracy",
                "missed",
                "false rejections",
                "model calls",
            ],
            rows,
        )
        + "\n\nAll-pages letters, verified rows only; each ablation changes one thing from the "
        "main run. Declared before any test run and run once. Model calls are new retry and "
        "fallback calls in that run (repeated in each of its rows); a retry the main run "
        "already made is served from the cache and not counted again.\n"
    )


def block_old_tests(cfg: VerifyConfig) -> str:
    out = []
    for split, group in OLD:
        rows = []
        for pipeline in PIPELINES:
            main = _main(cfg, split, pipeline)
            if main is not None:
                rows += comparison_rows(main, group, pipeline)
        out.append(f"#### {GROUP_LABELS[group]}\n")
        out.append(table(COMPARISON_HEADER, rows) + "\n" if rows else "Not run yet.\n")
    out.append(
        "Seen during design: these sets' failures are what this work answers. The single-page "
        "baseline reproduces the Step 3 rows exactly (checked by the run, which stops "
        "otherwise). Real photos are per page only.\n"
    )
    return "\n".join(out)


def _failure_rows(
    cfg: VerifyConfig, images: dict[str, Path], pipeline: str, crops: bool
) -> list[list[str]]:
    runs = _runs(cfg, "test_v2", pipeline)
    main = next((n for n, m in runs.items() if m["role"] == "main"), None)
    if main is None:
        return []
    folder = run_dir(cfg, "test_v2", pipeline, main)
    scored = [s for s in read_scored(folder) if s.system == "verified"]
    records = {r.question_id: r for r in read_records(folder)}
    by_q: dict[str, Scored] = {s.row.question_id: s for s in scored}
    assets = cfg.paths.results / ASSETS_DIR
    if crops:
        for old in assets.glob(f"{pipeline}_[0-9][0-9]_*.jpg"):
            old.unlink()
    rows = []
    for rank, row in enumerate(worst([s.row for s in scored], FAILURES), start=1):
        s, rec = by_q[row.question_id], records[row.question_id]
        item_id = (
            rec.source.item_id
            if rec.source
            else (rec.candidates[0].item_id if rec.candidates else None)
        )
        name = ""
        if crops and item_id is not None:
            path = images.get(item_id)
            if path is not None:
                name = f"{pipeline}_{rank:02d}_{row.question_id}.jpg"
                crop(path, None, rec.source.box if rec.source else None, assets / name)
        cue = rec.source.cue if rec.source else None
        rows.append(
            [
                str(rank),
                row.layout,
                SOURCE_LABELS.get(row.source, row.source),
                PAGE_SETS[s.page_set],
                row.type,
                row.outcome + (" (dangerous)" if row.dangerous else ""),
                s.status or "-",
                f"'{cue}'" if cue else "-",
                ", ".join(s.rejections) or "-",
                f"![{name}]({ASSETS_DIR}/{name})" if name else "-",
            ]
        )
    return rows


def _image_paths(cfg: VerifyConfig, root: Path) -> dict[str, Path]:
    from noticewise.evals.config import load_eval_config
    from noticewise.verify.campaign import VerifyError, load_split

    try:
        data = load_split(cfg, load_eval_config(cfg.eval_config, root=root), "test_v2", root)
    except (VerifyError, FileNotFoundError):
        return {}
    return {i.item_id: root / i.image.path for i in data.items}


def block_failures(cfg: VerifyConfig, root: Path, crops: bool) -> str:
    out = []
    images = _image_paths(cfg, root) if crops and _main(cfg, "test_v2", "vlm") else {}
    for pipeline in PIPELINES:
        rows = _failure_rows(cfg, images, pipeline, crops)
        out.append(f"#### {PIPELINE_NAMES[pipeline]}\n")
        out.append(
            table(
                [
                    "#",
                    "layout",
                    "source",
                    "pages",
                    "question",
                    "outcome",
                    "status",
                    "label words",
                    "rejected first answers",
                    "crop",
                ],
                rows,
            )
            + "\n"
            if rows
            else "Not run yet.\n"
        )
    out.append(
        "The worst verified failures on test_v2 by the Step 3 ranking (dangerous first, then "
        "confidence), at most three per notice. A crop shows the page of the accepted answer "
        "with the supporting box in red; a failure with no accepted answer shows the first "
        "page that stated one.\n"
    )
    return "\n".join(out)


def block_ledger(cfg: VerifyConfig) -> str:
    rows = []
    for e in read_ledger(cfg.paths.results / LEDGER_FILE):
        note = e.get("rerun_reason") or e.get("note") or ""
        if e["event"] == "finished":
            calls = e["summary"]["extraction"]
            note = f"{calls['model_calls']} extraction calls, {calls['cached']} cached"
        rows.append(
            [
                e["time"],
                e["event"],
                e.get("pipeline") or "-",
                e["split"],
                "yes" if e.get("seen_during_design") else "",
                note,
            ]
        )
    if not rows:
        return "No test runs yet.\n"
    return table(["time", "event", "pipeline", "split", "seen during design", "note"], rows) + "\n"


BLOCKS: Final = (
    "selection",
    "val",
    "tagging",
    "headline",
    "verifier",
    "ablations",
    "old_tests",
    "failures",
    "ledger",
)


def render_blocks(
    cfg: VerifyConfig, eval_cfg: EvalConfig, root: Path, *, crops: bool = True
) -> dict[str, str]:
    del eval_cfg  # the paths of record are in the verify config
    return {
        "selection": block_selection(cfg),
        "val": block_val(cfg),
        "tagging": block_tagging(cfg),
        "headline": block_headline(cfg),
        "verifier": block_verifier(cfg),
        "ablations": block_ablations(cfg),
        "old_tests": block_old_tests(cfg),
        "failures": block_failures(cfg, root, crops),
        "ledger": block_ledger(cfg),
    }


def wrap(name: str, body: str) -> str:
    return f"<!-- BEGIN GENERATED: {name} -->\n{body.rstrip()}\n<!-- END GENERATED: {name} -->"


def skeleton() -> str:
    parts = ["# Step 7: page-aware answering and the source verifier\n"]
    for name in BLOCKS:
        parts.append(f"## {name.replace('_', ' ').capitalize()}\n\n{wrap(name, 'Not run yet.')}\n")
    return "\n".join(parts)


def update_report(path: Path, blocks: dict[str, str]) -> str:
    text = path.read_text(encoding="utf-8") if path.is_file() else skeleton()

    def replace(match: re.Match[str]) -> str:
        name = match["name"]
        return wrap(name, blocks[name]) if name in blocks else match[0]

    updated = BLOCK_RE.sub(replace, text)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(updated, encoding="utf-8")
    return updated


__all__: Sequence[str] = ("REPORT_FILE", "render_blocks", "update_report")
