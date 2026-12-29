"""Builders for the Step 7 unit tests: OCR lines, items, questions and extractions by hand."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from noticewise.data.dataset.schema import Evidence, ImageRef, Item, Question
from noticewise.verify.config import Context, CueTable, load_verify_config
from noticewise.verify.cues import PageRoles, tag_page
from noticewise.verify.verifier import PageInput
from noticewise.vision.ocr import Line, Word
from noticewise.vision.schema import ABSENT, FIELD_NAMES, Box, Extraction, FieldReading
from tests.conftest import REPO_ROOT

CHAR_W = 10.0
LINE_H = 20.0
GAP = 10.0


def repo_cues() -> tuple[CueTable, Context]:
    cfg = load_verify_config(root=REPO_ROOT)
    return cfg.cues, cfg.context


def line(line_id: int, text: str, *, row: float | None = None, x: float = 0.0) -> Line:
    """Words laid out left to right on row ``row`` (one row per line id by default)."""
    y = (line_id if row is None else row) * (LINE_H + GAP)
    words = []
    pos = x
    for w in text.split():
        words.append(Word(w, (pos, y, pos + CHAR_W * len(w), y + LINE_H), 95.0))
        pos += CHAR_W * (len(w) + 1)
    return Line(line_id, tuple(words))


def page(*texts: str) -> list[Line]:
    return [line(i, t) for i, t in enumerate(texts)]


def tagged(lines: Sequence[Line]) -> PageRoles:
    cues, ctx = repo_cues()
    return tag_page(lines, cues, ctx)


def roles_of(lines: Sequence[Line]) -> dict[str, str]:
    """value text -> role (the last occurrence of each text wins)."""
    return {t.occurrence.text: t.role for t in tagged(lines).tagged}


def item(notice: str = "s9-000001", page_no: int = 0, pages: int = 2, **kw: Any) -> Item:
    data: dict[str, Any] = {
        "item_id": f"clean-{notice}-p{page_no}",
        "notice_id": notice,
        "page": page_no,
        "page_count": pages,
        "notice_type": "coverage_renewal_request",
        "layout": "layout_a_letter",
        "split": "test_v2",
        "rule": "held_out_run",
        "source": "clean",
        "condition": "clean",
        "images": {"original": ImageRef(path="x.png", width=100, height=100, sha256="0" * 64)},
        "default_image": "original",
        "box_tolerance": "exact",
        "fields": (),
    }
    data.update(kw)
    return Item(**data)


def question(
    the_item: Item,
    qtype: str,
    kind: str,
    answer: Any,
    *,
    answerable: bool = True,
    reason: str | None = None,
    withheld: Any = None,
    withheld_pages: tuple[int, ...] = (),
    distractors: Sequence[str] = (),
    params: dict[str, str | int] | None = None,
    qid: str = "q_000000000001",
) -> Question:
    def ev(text: str, role: str = qtype) -> Evidence:
        return Evidence(
            path="fields.dates[0]",
            role=role,
            text=text,
            occurrence=0,
            line=0,
            polygon_px=((0, 0), (1, 0), (1, 1), (0, 1)),
            bbox_px=(0, 0, 1, 1),
            in_frame="full",
            visible_fraction=1.0,
        )

    return Question(
        question_id=qid,
        item_id=the_item.item_id,
        notice_id=the_item.notice_id,
        split=the_item.split,
        source=the_item.source,
        condition=the_item.condition,
        layout=the_item.layout,
        image_variant="original",
        image_path="x.png",
        images={"original": "x.png"},
        type=qtype,
        kind=kind,  # type: ignore[arg-type]
        params=params or {},
        question="?",
        answerable=answerable,
        unanswerable_reason=None if answerable else (reason or "other_page"),  # type: ignore[arg-type]
        answer=answer if answerable else None,
        answer_text=("x",) if answerable else (),
        evidence=(ev("x"),) if answerable else (),
        distractors=tuple(ev(d, "other") for d in distractors),
        withheld_answer=None if answerable else withheld,
        withheld_pages=() if answerable else withheld_pages,
        box_tolerance="exact",
    )


def extraction(
    item_id: str,
    values: dict[str, str] | None = None,
    *,
    deadline_type: str | None = None,
    confidence: float = 0.95,
    documents: Sequence[tuple[str, str | None]] = (),
) -> Extraction:
    from noticewise.vision.schema import DocumentReading

    fields = dict.fromkeys(FIELD_NAMES, ABSENT)
    for name, value in (values or {}).items():
        fields[name] = FieldReading(state="read", value=value, box=None, confidence=confidence)
    return Extraction(
        item_id=item_id,
        pipeline="test",
        fields=fields,
        documents=tuple(
            DocumentReading(
                text=t, due=d, box=None, confidence=confidence, due_confidence=confidence
            )
            for t, d in documents
        ),
        deadline_type=deadline_type,  # type: ignore[arg-type]
        deadline_type_confidence=confidence if deadline_type else None,
        schema_valid=True,
        raw_output="",
        cache_key="k",
        latency_s=0.0,
    )


def identity(box: Box) -> Box:
    return box


def page_input(
    position: int, the_item: Item, q: Question | None, ex: Extraction, lines: Sequence[Line]
) -> PageInput:
    return PageInput(position, the_item, q, ex, tagged(lines), identity)
