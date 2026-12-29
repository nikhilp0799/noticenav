"""test_v2 data (decision 6) and letters (plan section 1)."""

from __future__ import annotations

from pathlib import Path

import pytest

from noticewise.config import ConfigError
from noticewise.data.config import DataConfig
from noticewise.data.dataset.build import read_questions, read_splits
from noticewise.data.dataset.config import SplitSettings
from noticewise.data.dataset.splits import assign_notice, leakage_check
from noticewise.data.generate import RunResult, generate_run, load_layouts
from noticewise.verify.letters import _reason, build_letters, letter_question_id
from tests.conftest import REPO_ROOT
from tests.fixtures.dataset import Built, dataset_config
from tests.fixtures.verify import V2_LAYOUTS, VerifyWorkspace
from tests.verify.helpers import item, question

CRR = "coverage_renewal_request"


def test_layouts_keep_a_run_fixed_and_are_deterministic(
    data_cfg: DataConfig, v2_run: RunResult, tmp_path: Path
) -> None:
    again = generate_run(data_cfg, n=3, seed=9, out=tmp_path / "again", layouts=V2_LAYOUTS)
    assert (again.out / "ground_truth.jsonl").read_bytes() == (
        v2_run.out / "ground_truth.jsonl"
    ).read_bytes()
    assert set(v2_run.manifest["templates"]) == {f"{CRR}/{x}" for x in V2_LAYOUTS}
    with pytest.raises(ConfigError, match="unknown layout"):
        load_layouts(data_cfg, [CRR], ["layout_z_missing"])
    with pytest.raises(ConfigError, match="leaves no layout"):
        load_layouts(data_cfg, [CRR], [])


def test_a_held_out_run_is_test_v2_and_moves_no_item(
    verify_ws: VerifyWorkspace, built: Built
) -> None:
    items, _ = read_splits(verify_ws.eval_cfg.paths.dataset, REPO_ROOT)
    v2 = [i for i in items if i.split == "test_v2"]
    assert {i.notice_id for i in v2} == {"s9-000000", "s9-000001", "s9-000002"}
    assert {i.rule for i in v2} == {"held_out_run"}
    assert {i.layout for i in v2} == set(V2_LAYOUTS)  # E goes to test_v2, not unseen
    before, _ = read_splits(built.out, REPO_ROOT)
    old = {i.item_id: i.split for i in before}
    assert {i.item_id: i.split for i in items if i.item_id in old} == old
    questions = read_questions(verify_ws.eval_cfg.paths.dataset)
    assert {q.split for q in questions} >= {"test_v2"}
    paths = {"image_path", "images"}  # the two datasets live in different folders
    old_q = {q.question_id: q.model_dump(exclude=paths) for q in read_questions(built.out)}
    same = [
        q.model_dump(exclude=paths) == old_q[q.question_id]
        for q in questions
        if q.question_id in old_q
    ]
    assert len(same) == len(old_q)
    assert all(same)


def test_the_leakage_check_guards_test_v2(verify_ws: VerifyWorkspace) -> None:
    items, _ = read_splits(verify_ws.eval_cfg.paths.dataset, REPO_ROOT)
    settings = SplitSettings(
        version=1,
        salt="noticewise-split-v1",
        fractions={"train": 0.7, "val": 0.1, "test": 0.2},  # type: ignore[arg-type]
        held_out_layouts=("layout_e_two_column",),
        held_out_run_layouts=("layout_f_staggered_table",),
    )
    v2 = next(i for i in items if i.split == "test_v2")
    leaked = v2.model_copy(
        update={"item_id": "clean-s9-000000-p9", "split": "test", "rule": "hash"}
    )
    calibration = [i.photo_id or "" for i in items if i.split == "calibration"]
    report = leakage_check([*items, leaked], settings, calibration)
    assert report["notices_in_more_than_one_split"]["count"] == 1
    assert report["held_out_run_split_mismatch"]["count"] == 0
    assert report["held_out_run_layout_elsewhere"]["count"] > 0  # the printset's layout F
    clean = SplitSettings(**{**settings.model_dump(), "held_out_run_layouts": ()})
    assert leakage_check(items, clean, calibration)["passed"]
    assert assign_notice("s9-000000", "layout_a_letter", clean, "test_v2").rule == "held_out_run"


def test_a_run_cannot_be_both_synthetic_and_held_out(tmp_path: Path) -> None:
    with pytest.raises(Exception, match="not both"):
        dataset_config(
            tmp_path,
            runs=[tmp_path / "run"],
            sources={"held_out_runs": {str(tmp_path / "run"): "test_v2"}},
        )


def test_letters_follow_the_2c_questions(verify_ws: VerifyWorkspace) -> None:
    from noticewise.verify.campaign import load_split

    data = load_split(verify_ws.cfg, verify_ws.eval_cfg, "test_v2", REPO_ROOT)
    letters = build_letters(data.items, data.questions)
    singles = [lq for lq in letters if lq.letter.page_set == "single"]
    by_id = {q.question_id: q for qs in data.questions.values() for q in qs}
    assert len(singles) == len(by_id)
    for lq in singles:
        q = by_id[lq.question_id]
        assert (lq.answerable, lq.reason, lq.answer, lq.kind) == (
            q.answerable,
            q.unanswerable_reason,
            q.answer,
            q.kind,
        )
    alls = [lq for lq in letters if lq.letter.page_set == "all"]
    assert {lq.letter.source for lq in alls} == {"clean", "simulated"}
    clean_a = [
        lq
        for lq in alls
        if lq.letter.notice_id == "s9-000000"
        and lq.letter.source == "clean"
        and lq.type == "response_deadline"
    ]
    assert len(clean_a) == 1
    lq = clean_a[0]
    assert lq.answerable
    assert len(lq.per_page) == 2
    page2 = lq.per_page[1]
    assert page2 is not None
    assert not page2.answerable  # page 2 alone does not print it
    assert page2.unanswerable_reason == "other_page"
    assert lq.question_id == letter_question_id(lq.letter.letter_id, "response_deadline", "{}")


def test_letter_reasons() -> None:
    it = item()
    cut = question(it, "case_number", "id", None, answerable=False, reason="cut_off")
    other = question(it, "case_number", "id", None, answerable=False, reason="other_page")
    masked = question(it, "ssn", "ssn", None, answerable=False, reason="ssn_masked")
    assert _reason([other, cut]) == "cut_off"
    assert _reason([other, masked]) == "ssn_masked"
    assert _reason([other]) == "other_page"


def test_dvc_verify_stages() -> None:
    import yaml

    from noticewise.cli import app

    spec = yaml.safe_load((REPO_ROOT / "dvc.yaml").read_text(encoding="utf-8"))["stages"]
    group = next(g for g in app.registered_groups if g.name == "verify")
    assert group.typer_instance is not None
    commands = {c.name for c in group.typer_instance.registered_commands}
    verify = {k: v for k, v in spec.items() if k.startswith("verify_")}
    assert set(verify) == {
        "verify_simulated",
        *(f"verify_{s}_{p}" for s in ("val", "test") for p in ("ocr_llm", "vlm")),
    }
    for name, stage in verify.items():
        cmds = stage["cmd"] if isinstance(stage["cmd"], list) else [stage["cmd"]]
        for cmd in cmds:
            words = cmd.split()
            i = words.index("verify")
            assert words[i + 1] in commands, name
    assert spec["verify_test_vlm"]["frozen"] is True
    assert spec["verify_test_ocr_llm"]["frozen"] is True
    assert "--layouts" in spec["generate"]["cmd"]
    assert "layout_g_three_page" not in spec["generate"]["cmd"]
    assert "layout_g_three_page" in spec["generate_v2"]["cmd"]
    assert "data/synthetic/s2-n140" in spec["splits"]["deps"]
