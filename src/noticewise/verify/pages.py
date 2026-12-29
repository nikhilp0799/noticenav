"""Each page's OCR role map, and the cue table's accuracy against ground truth.

The page's words are pipeline A's frozen Tesseract OCR (decision 2): the same settings, the
same cache and the same public accessor (``OcrLlmExtractor.page_text``) as the Step 3
runs, so no OCR is redone and Step 3's code is unchanged. Both pipelines are verified
against these words; B gets no OCR of its own.

Tagging accuracy compares every value the tagger found with the ground-truth field whose
box it overlaps (``cues.truth_roles``); values that overlap no field are left out.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from noticewise.data.dataset.items import NoticeSource
from noticewise.data.dataset.schema import Item
from noticewise.data.schema import Notice
from noticewise.evals.cache import JsonCache
from noticewise.evals.config import EvalConfig
from noticewise.verify.config import VerifyConfig
from noticewise.verify.cues import (
    DEADLINE_ROLES,
    UNKNOWN,
    PageRoles,
    tag_page,
    truth_roles,
)
from noticewise.vision.ocr_llm import OcrLlmExtractor, PageText
from noticewise.vision.pipeline import OcrLlmSettings
from noticewise.vision.schema import Box

RoleSource = Literal["cues", "oracle"]


@dataclass
class PageReader:
    """Role maps of pages from pipeline A's frozen OCR (cached)."""

    ocr: OcrLlmExtractor
    cfg: VerifyConfig

    @classmethod
    def create(
        cls,
        eval_cfg: EvalConfig,
        cfg: VerifyConfig,
        root: Path,
        notices: Mapping[str, NoticeSource] | None = None,
    ) -> PageReader:
        if eval_cfg.frozen is None or eval_cfg.frozen.ocr_llm is None:
            raise ValueError("pipeline A's frozen settings are needed for the page words")
        settings = OcrLlmSettings.model_validate(eval_cfg.frozen.ocr_llm.settings)
        ocr = OcrLlmExtractor(
            settings,
            eval_cfg.spec(settings.model),
            root=root,
            ocr_cache=JsonCache(eval_cfg.paths.cache / "ocr"),
            max_tokens=eval_cfg.max_tokens,
            notices=notices,
        )
        return cls(ocr, cfg)

    def text(self, item: Item) -> PageText:
        return self.ocr.page_text(item, item.image)

    def roles(self, item: Item, source: RoleSource = "cues") -> tuple[PageRoles, PageText]:
        text = self.text(item)
        override = None
        if source == "oracle":
            override = truth_roles(((f.role, f.bbox_px) for f in item.fields), text.box_to_original)
        return tag_page(text.lines, self.cfg.cues, self.cfg.context, roles_override=override), text


def tagging_rows(
    item: Item, roles: PageRoles, text: PageText, notice: Notice
) -> list[dict[str, Any]]:
    """One row per found value that overlaps a ground-truth field, and one per page with a
    response deadline for the deadline type."""
    truth = truth_roles(((f.role, f.bbox_px) for f in item.fields), text.box_to_original)
    rows: list[dict[str, Any]] = []
    for t in roles.tagged:
        role = truth(t.occurrence)
        if role is None:
            continue
        rows.append(
            {
                "what": "role",
                "layout": item.layout,
                "kind": t.occurrence.kind,
                "truth": role,
                "tagged": t.role,
            }
        )
    deadline = [t for t in roles.tagged if t.role == "response_deadline"]
    if deadline:
        own: set[str] = set()
        for t in deadline:
            own |= t.types
        types = own or set(roles.page_types)
        found = next(iter(types)) if len(types) == 1 else ("none" if not types else "both")
        rows.append(
            {
                "what": "type",
                "layout": item.layout,
                "kind": "date",
                "truth": notice.fields.deadline_type,
                "tagged": found,
            }
        )
    return rows


def summarize_tagging(rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Accuracy and unknown rate of roles, per layout and per true role; type accuracy."""
    rows = list(rows)

    def block(subset: list[dict[str, Any]]) -> dict[str, Any]:
        n = len(subset)
        right = sum(r["truth"] == r["tagged"] for r in subset)
        unknown = sum(r["tagged"] in (UNKNOWN, "none") for r in subset)
        return {
            "n": n,
            "accuracy": round(right / n, 4) if n else None,
            "unknown": round(unknown / n, 4) if n else None,
            "wrong": round((n - right - unknown) / n, 4) if n else None,
        }

    roles = [r for r in rows if r["what"] == "role"]
    types = [r for r in rows if r["what"] == "type"]
    by_layout: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_role: dict[str, list[dict[str, Any]]] = defaultdict(list)
    type_by_layout: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in roles:
        by_layout[r["layout"]].append(r)
        by_role[r["truth"]].append(r)
    for r in types:
        type_by_layout[r["layout"]].append(r)
    confusions = Counter((r["truth"], r["tagged"]) for r in roles if r["truth"] != r["tagged"])
    return {
        "roles": block(roles),
        "roles_by_layout": {k: block(v) for k, v in sorted(by_layout.items())},
        "roles_by_truth": {k: block(v) for k, v in sorted(by_role.items())},
        "deadline_roles": block([r for r in roles if r["truth"] in DEADLINE_ROLES]),
        "type": block(types),
        "type_by_layout": {k: block(v) for k, v in sorted(type_by_layout.items())},
        "top_confusions": [
            {"truth": t, "tagged": g, "n": n} for (t, g), n in confusions.most_common(15)
        ],
    }


def to_original(text: PageText) -> Any:
    def convert(box: Box) -> Box:
        return text.box_to_original(box)

    return convert
