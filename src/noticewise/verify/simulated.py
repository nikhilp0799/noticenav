"""Simulated photos of test_v2 (decision 6), by Step 3's rule in a folder of their own.

Every clean test_v2 page gets one simulated photo from the 2B simulator and the
augmentation recipes, exactly as Step 3 made its simulated set (``evals/simulated.py``):
pages in item-id order, recipes in name order and cycled, each photo's seed a hash of the
salt and the item id. Step 3's own set and config are not touched: ``configs/eval.yaml``
hashes its simulated split list, so test_v2's photos are configured in
``configs/verify.yaml`` and written to ``data/eval/simulated_test_v2``.
"""

from __future__ import annotations

import json
import shutil
from collections import Counter
from pathlib import Path
from typing import Any

from noticewise.data.dataset.augment import photographed_item
from noticewise.data.dataset.build import read_splits
from noticewise.data.dataset.config import DatasetConfig
from noticewise.data.dataset.questions import questions_for
from noticewise.data.dataset.schema import Item, Question
from noticewise.evals.config import EvalConfig
from noticewise.evals.run import SIMULATED_ITEMS, SIMULATED_MANIFEST, SIMULATED_QUESTIONS
from noticewise.evals.simulated import IMAGES_DIR, seed_for
from noticewise.verify.config import VerifyConfig


def plan(items: list[Item], recipes: list[str], cfg: VerifyConfig) -> list[tuple[Item, str, int]]:
    out = []
    names = sorted(recipes)
    for split in cfg.simulated.splits:
        pages = sorted(
            (i for i in items if i.split == split and i.source == "clean"),
            key=lambda i: i.item_id,
        )
        for n, item in enumerate(pages):
            out.append((item, names[n % len(names)], seed_for(cfg.simulated.salt, item.item_id)))
    return out


def build_simulated(
    cfg: VerifyConfig, eval_cfg: EvalConfig, dataset_cfg: DatasetConfig, root: Path
) -> dict[str, Any]:
    items, sources = read_splits(eval_cfg.paths.dataset, root)
    final = cfg.paths.simulated
    partial = final.with_name(final.name + ".partial")
    if partial.exists():
        shutil.rmtree(partial)
    (partial / IMAGES_DIR).mkdir(parents=True)
    made: list[Item] = []
    questions: list[Question] = []
    for clean, recipe, seed in plan(items, list(dataset_cfg.augment.recipes), cfg):
        source = sources[clean.notice_id]
        item = photographed_item(
            clean,
            source,
            recipe,
            seed,
            dataset_cfg.augment,
            partial / IMAGES_DIR,
            root,
            item_id=f"sim-{clean.notice_id}-p{clean.page}",
            item_source="simulated",
            final_images_dir=final / IMAGES_DIR,
        )
        made.append(item)
        questions += questions_for(item, source.notice, dataset_cfg.questions).questions
    if not made:
        shutil.rmtree(partial)
        raise ValueError(f"no clean pages in {list(cfg.simulated.splits)}; build the dataset first")
    (partial / SIMULATED_ITEMS).write_text(
        "".join(i.model_dump_json() + "\n" for i in made), encoding="utf-8"
    )
    (partial / SIMULATED_QUESTIONS).write_text(
        "".join(q.model_dump_json() + "\n" for q in questions), encoding="utf-8"
    )
    manifest = {
        "simulated": cfg.simulated.model_dump(mode="json"),
        "augment_version": dataset_cfg.augment.version,
        "items": len(made),
        "items_by_split_recipe": {
            f"{s}/{r}": n
            for (s, r), n in sorted(Counter((i.split, i.condition) for i in made).items())
        },
        "questions": len(questions),
        "answerable": sum(q.answerable for q in questions),
        "label": "simulated photo (synthetic); evaluation only, never pooled with real photos",
    }
    (partial / SIMULATED_MANIFEST).write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    if final.exists():
        shutil.rmtree(final)
    partial.rename(final)
    return manifest


def read_simulated(cfg: VerifyConfig) -> tuple[list[Item], list[Question]]:
    folder = cfg.paths.simulated
    if not (folder / SIMULATED_MANIFEST).is_file():
        raise FileNotFoundError(
            f"{folder}: no simulated set; run noticewise verify build-simulated"
        )
    items = [
        Item.model_validate_json(x)
        for x in (folder / SIMULATED_ITEMS).read_text(encoding="utf-8").splitlines()
    ]
    questions = [
        Question.model_validate_json(x)
        for x in (folder / SIMULATED_QUESTIONS).read_text(encoding="utf-8").splitlines()
    ]
    return items, questions
