"""The whole Step 7 path with fake models: val selection, freeze, test runs with the declared
ablations, the ledger and its refusals, the Step 3 baseline check, the report and the CLI.
No model is ever loaded."""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

from noticewise import eval_cli
from noticewise.cli import app
from noticewise.evals.metrics import score_one
from noticewise.evals.run import ModelPool, RunSpec, execute, load_eval_set, write_run
from noticewise.verify.campaign import (
    LEDGER_FILE,
    VerifyError,
    check_step3_baseline,
    code_sha256,
    freeze,
    frozen_settings,
    frozen_winners,
    load_split,
    read_ledger,
    read_records,
    read_scored,
    record_contact,
    require_frozen,
    run_dir,
    run_test,
    run_val,
    tagging_report,
    val_metrics_file,
)
from noticewise.verify.config import FrozenBlock, load_verify_config
from noticewise.verify.letters import build_letters
from noticewise.verify.metrics import baseline_row
from noticewise.verify.report import REPORT_FILE, render_blocks, update_report
from tests.conftest import REPO_ROOT
from tests.fixtures.verify import VerifyWorkspace, write_configs

runner = CliRunner()


@dataclass
class Campaign:
    ws: VerifyWorkspace
    selections: dict[str, dict[str, Any]]
    v2: dict[str, dict[str, Any]]
    old: dict[str, Any]


def _step3_main_run(ws: VerifyWorkspace, pipeline: str, split: str, pool: ModelPool) -> None:
    settings, tau = frozen_settings(ws.eval_cfg, pipeline)  # type: ignore[arg-type]
    eval_set = load_eval_set(ws.eval_cfg, split, REPO_ROOT)
    spec = RunSpec(split, settings, tau=tau)
    write_run(ws.eval_cfg, execute(spec, eval_set, ws.eval_cfg, REPO_ROOT, pool))


@pytest.fixture(scope="module")
def campaign(verify_ws: VerifyWorkspace) -> Campaign:
    ws = verify_ws
    pool = ModelPool(ws.factory())
    selections = {}
    for p in ("ocr_llm", "vlm"):
        selections[p] = run_val(ws.cfg, ws.eval_cfg, p, REPO_ROOT, pool)  # type: ignore[arg-type]
        val_metrics_file(ws.cfg, p, selections[p])
    with pytest.raises(VerifyError, match="need frozen settings"):
        run_test(ws.cfg, ws.eval_cfg, "vlm", "test_v2", REPO_ROOT, pool)
    freeze(
        ws.verify_file,
        frozen_winners(ws.cfg, ("ocr_llm", "vlm")),
        eval_cfg=ws.eval_cfg,
        root=REPO_ROOT,
    )
    cfg = ws.reload()
    v2 = {p: run_test(cfg, ws.eval_cfg, p, "test_v2", REPO_ROOT, pool) for p in ("ocr_llm", "vlm")}  # type: ignore[arg-type]
    _step3_main_run(ws, "vlm", "test", pool)
    old = run_test(cfg, ws.eval_cfg, "vlm", "test", REPO_ROOT, pool)
    return Campaign(ws, selections, v2, old)


def test_val_selects_the_trace_setting_and_tau(campaign: Campaign) -> None:
    for sel in campaign.selections.values():
        assert sel["stages"][0]["knob"] == "trace"
        assert set(sel["stages"][0]["table"]) == {"trace_exact", "trace_fuzzy"}
        assert sel["winner_run"] in ("trace_exact", "trace_fuzzy")
        assert 0 <= sel["tau"] < 1
    cfg = campaign.ws.cfg
    assert cfg.frozen is not None
    assert cfg.frozen.ocr_llm is not None
    assert cfg.frozen.code_sha256 == code_sha256(REPO_ROOT)
    assert (cfg.paths.results / "step7_metrics" / "val_vlm.json").is_file()


def test_test_v2_runs_the_main_setting_and_every_declared_ablation(campaign: Campaign) -> None:
    cfg = campaign.ws.cfg
    for pipeline, summary in campaign.v2.items():
        roles = summary["runs"]
        assert list(roles.values()) == ["main", *(f"ablation:{a}" for a in cfg.ablations)]
        for name in roles:
            folder = run_dir(cfg, "test_v2", pipeline, name)
            assert (folder / "metrics.json").is_file()
            scored = read_scored(folder)
            assert {s.system for s in scored} == {"baseline", "verified"}
            assert {s.page_set for s in scored} == {"single", "all"}
            assert {s.group for s in scored} <= {"v2_seen", "v2_e", "v2_g"}
        main = run_dir(cfg, "test_v2", pipeline, next(iter(roles)))
        records = read_records(main)
        assert {r.status for r in records} >= {"answered", "not_on_pages"}
        assert summary["extraction"]["model_calls"] > 0
    ledger = read_ledger(cfg.paths.results / LEDGER_FILE)
    finished = [(e["pipeline"], e["split"]) for e in ledger if e["event"] == "finished"]
    assert ("vlm", "test_v2") in finished
    assert ("ocr_llm", "test_v2") in finished


def test_the_verifier_removes_cross_role_deadlines(campaign: Campaign) -> None:
    cfg = campaign.ws.cfg
    for pipeline, summary in campaign.v2.items():
        scored = read_scored(run_dir(cfg, "test_v2", pipeline, next(iter(summary["runs"]))))
        for system in ("baseline", "verified"):
            rows = [s for s in scored if s.system == system and s.row.deadline]
            assert rows
        verified_cross = sum(
            s.cross_role for s in scored if s.system == "verified" and s.row.deadline
        )
        baseline_cross = sum(
            s.cross_role for s in scored if s.system == "baseline" and s.row.deadline
        )
        assert verified_cross <= baseline_cross


def test_the_old_sets_reproduce_step3_and_are_seen_during_design(campaign: Campaign) -> None:
    assert campaign.old["step3_baseline_check"]["identical"] > 0
    assert list(campaign.old["runs"].values()) == ["main"]  # no ablations on old sets
    ledger = read_ledger(campaign.ws.cfg.paths.results / LEDGER_FILE)
    started = [e for e in ledger if e["event"] == "started" and e["split"] == "test"]
    assert started[-1]["seen_during_design"] is True
    scored = read_scored(run_dir(campaign.ws.cfg, "test", "vlm", next(iter(campaign.old["runs"]))))
    tampered = [s for s in scored if s.row.question_id != scored[0].row.question_id]
    with pytest.raises(VerifyError, match="does not reproduce Step 3"):
        check_step3_baseline(campaign.ws.eval_cfg, "vlm", "test", tampered)


def test_a_second_run_needs_a_reason_and_reruns_come_from_the_cache(campaign: Campaign) -> None:
    ws = campaign.ws
    pool = ModelPool(ws.factory())
    with pytest.raises(VerifyError, match="needs --rerun-reason"):
        run_test(ws.cfg, ws.eval_cfg, "vlm", "test_v2", REPO_ROOT, pool, only_main=True)
    again = run_test(
        ws.cfg, ws.eval_cfg, "vlm", "test_v2", REPO_ROOT, pool, rerun_reason="test", only_main=True
    )
    assert again["extraction"]["model_calls"] == 0
    assert set(again["retry_calls"].values()) == {0}
    assert pool.loads == 0
    with pytest.raises(VerifyError, match="not a test split"):
        run_test(ws.cfg, ws.eval_cfg, "vlm", "val", REPO_ROOT, pool, rerun_reason="x")


def test_any_change_after_freezing_refuses_test_runs(campaign: Campaign, tmp_path: Path) -> None:
    ws = campaign.ws
    assert ws.cfg.frozen is not None
    edited = tmp_path / "verify.yaml"
    text = ws.verify_file.read_text(encoding="utf-8")
    edited.write_text(text.replace("max_walk: 8", "max_walk: 9"), encoding="utf-8")
    with pytest.raises(VerifyError, match=r"configs/verify\.yaml changed"):
        require_frozen(load_verify_config(edited, root=REPO_ROOT), ws.eval_cfg, REPO_ROOT)
    for field, what in (
        ("code_sha256", "verifier code"),
        ("scorer_sha256", "Step 3 scorer"),
        ("eval_config_sha256", r"configs/eval\.yaml"),
    ):
        block = FrozenBlock(**{**ws.cfg.frozen.model_dump(), field: "0" * 64})
        with pytest.raises(VerifyError, match=what):
            require_frozen(ws.cfg.model_copy(update={"frozen": block}), ws.eval_cfg, REPO_ROOT)
    with pytest.raises(VerifyError, match="already frozen"):
        freeze(ws.verify_file, {}, eval_cfg=ws.eval_cfg, root=REPO_ROOT)


def test_the_repo_step3_config_and_scorer_are_unchanged() -> None:
    from noticewise.evals.config import load_eval_config
    from noticewise.evals.freeze import require_frozen as step3_require_frozen

    cfg = load_eval_config(root=REPO_ROOT)
    step3_require_frozen(cfg, REPO_ROOT)  # raises if eval.yaml or the scorer files changed


def test_cue_tagging_reports(campaign: Campaign) -> None:
    ws = campaign.ws
    out = tagging_report(ws.cfg, ws.eval_cfg, "val", REPO_ROOT)
    assert out["clean"]["roles"]["n"] > 0
    assert tagging_report(ws.cfg, ws.eval_cfg, "test_v2", REPO_ROOT)  # after both runs
    assert tagging_report(ws.cfg, ws.eval_cfg, "train", REPO_ROOT)["clean"]["type"]["n"] > 0


def test_test_v2_tagging_waits_for_both_runs(verify_ws: VerifyWorkspace, tmp_path: Path) -> None:
    eval_file, verify_file = write_configs(tmp_path, verify_ws.eval_cfg.paths.dataset, None)
    del eval_file
    cfg = load_verify_config(verify_file, root=REPO_ROOT)
    with pytest.raises(VerifyError, match="only after both test runs"):
        tagging_report(cfg, verify_ws.eval_cfg, "test_v2", REPO_ROOT)
    with pytest.raises(VerifyError, match="no simulated set"):
        load_split(cfg, verify_ws.eval_cfg, "test_v2", REPO_ROOT)
    entry = record_contact(
        cfg.paths.results / LEDGER_FILE, split="test_v2", what="counts", note="n"
    )
    assert entry["event"] == "test_data_contact"


def test_single_page_baselines_equal_step3_rows(campaign: Campaign) -> None:
    ws = campaign.ws
    data = load_split(ws.cfg, ws.eval_cfg, "val", REPO_ROOT)
    letters = build_letters(data.items, data.questions)
    from noticewise.verify.campaign import extract

    extracted = extract(ws.eval_cfg, data, "vlm", REPO_ROOT, ModelPool(ws.factory()))
    singles = [lq for lq in letters if lq.letter.page_set == "single"]
    assert singles
    for lq in singles:
        q = lq.per_page[0]
        assert q is not None
        mine = baseline_row(lq, extracted.extractions, 0.0, "val").row
        step3 = score_one(q, extracted.extractions[q.item_id])
        assert (mine.prediction, mine.outcome, mine.confidence) == (
            step3.prediction,
            step3.outcome,
            step3.confidence,
        )


def test_the_report_is_generated(campaign: Campaign) -> None:
    ws = campaign.ws
    path = ws.cfg.paths.results / REPORT_FILE
    blocks = render_blocks(ws.cfg, ws.eval_cfg, REPO_ROOT, crops=True)
    text = update_report(path, blocks)
    for name in blocks:
        assert f"<!-- BEGIN GENERATED: {name} -->" in text
    assert "| A: OCR + text model | clean | all pages |" in blocks["headline"]
    assert "No letters of this set in the run." in blocks["headline"]  # no layout G here
    assert "| layouts A-D and F (fresh notices, seen layouts) |" in blocks["ablations"]
    assert any((ws.cfg.paths.results / "step7_assets").glob("*.jpg"))
    assert update_report(path, blocks) == text  # stable
    prose = text.replace("## Ledger", "Prose stays.\n\n## Ledger")
    path.write_text(prose, encoding="utf-8")
    assert "Prose stays." in update_report(path, blocks)


def test_cli(campaign: Campaign, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    ws = campaign.ws
    monkeypatch.setattr(eval_cli, "generator_factory", ws.factory)
    config = ("--config", str(ws.verify_file))
    result = runner.invoke(app, ["verify", "cues", "--split", "val", *config])
    assert result.exit_code == 0, result.output
    assert "val clean: roles" in result.output
    result = runner.invoke(
        app, ["verify", "run", "--pipeline", "vlm", "--split", "test_v2", "--dry-run", *config]
    )
    assert result.exit_code == 0, result.output
    assert "0 not cached" in result.output
    result = runner.invoke(
        app, ["verify", "run", "--pipeline", "vlm", "--split", "val", "--dry-run", *config]
    )
    assert result.exit_code == 1
    result = runner.invoke(
        app, ["verify", "run", "--pipeline", "vlm", "--split", "test", "--cache-only", *config]
    )
    assert result.exit_code == 1
    assert "--cache-only is for val" in result.output
    result = runner.invoke(
        app, ["verify", "run", "--pipeline", "vlm", "--split", "unseen", "--main-only", *config]
    )
    assert result.exit_code == 1  # the old unseen set: its Step 3 run is missing
    assert "no Step 3 main run" in result.output
    ledger = read_ledger(ws.cfg.paths.results / LEDGER_FILE)
    assert not [e for e in ledger if e["split"] == "test_unseen_layout"]
    result = runner.invoke(app, ["verify", "freeze", *config])
    assert result.exit_code == 1
    assert "already frozen" in result.output
    result = runner.invoke(app, ["verify", "report", "--no-crops", *config])
    assert result.exit_code == 0, result.output

    # A fresh, unfrozen copy: val from the cache, then freezing works once.
    _, fresh = write_configs(tmp_path, ws.eval_cfg.paths.dataset, None)
    raw = yaml.safe_load(fresh.read_text(encoding="utf-8"))
    raw["eval_config"] = str(ws.eval_file)
    raw["paths"] = {k: str(v) for k, v in ws.cfg.paths.model_dump().items()}
    raw["paths"]["runs"] = str(tmp_path / "runs")
    fresh.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    fresh_config = ("--config", str(fresh))
    result = runner.invoke(
        app, ["verify", "run", "--pipeline", "vlm", "--split", "val", "--cache-only", *fresh_config]
    )
    assert result.exit_code == 0, result.output
    assert "val winner" in result.output
    result = runner.invoke(app, ["verify", "freeze", *fresh_config])
    assert result.exit_code == 1  # ocr_llm has no val selection in this copy
    shutil.copytree(ws.cfg.paths.runs / "val" / "ocr_llm", tmp_path / "runs" / "val" / "ocr_llm")
    result = runner.invoke(app, ["verify", "freeze", *fresh_config])
    assert result.exit_code == 0, result.output
    assert json.loads(json.dumps(yaml.safe_load(fresh.read_text(encoding="utf-8"))["frozen"]))


def test_cli_build_simulated(verify_ws: VerifyWorkspace, tmp_path: Path) -> None:
    _, verify_file = write_configs(tmp_path, verify_ws.eval_cfg.paths.dataset, None)
    raw = yaml.safe_load(verify_file.read_text(encoding="utf-8"))
    raw["eval_config"] = str(verify_ws.eval_file)
    verify_file.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    result = runner.invoke(app, ["verify", "build-simulated", "--config", str(verify_file)])
    assert result.exit_code == 0, result.output
    assert "simulated:" in result.output
