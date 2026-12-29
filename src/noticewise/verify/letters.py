"""Letters and letter questions (plan section 1).

A letter is (notice, source, provided pages). Every image is a single-page letter whose
questions are Step 3's per-page questions, unchanged. Clean pages and simulated photos also
make one all-pages letter per notice (the simulated letter mixes recipes, one photo per
page); real photos are per page only, since few notices have every page photographed.

Truth comes from the 2C per-page questions, with no new labels. The questions of one
letter are grouped by (type, params); a letter question is answerable when its group is
answerable on some provided page, with that page's answer. Otherwise the reason is
``cut_off`` or ``out_of_frame`` if a provided page has one, else ``ssn_masked`` or
``not_printed`` as in 2C, else ``other_page`` (printed only on pages not provided).
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, Literal

from noticewise.data.dataset.questions import RANK
from noticewise.data.dataset.schema import Item, Question
from noticewise.evals.run import report_source

PageSet = Literal["single", "all"]
PAGE_SETS: Final[tuple[PageSet, ...]] = ("single", "all")
ALL_PAGES_SOURCES: Final = ("clean", "simulated")
FORCED: Final = ("ssn_masked", "not_printed")


@dataclass(frozen=True)
class Letter:
    letter_id: str
    notice_id: str
    split: str
    source: str  # reporting source (real photos split by label tier)
    layout: str
    condition: str
    page_set: PageSet
    items: tuple[Item, ...]  # the provided pages, in page order

    @property
    def page_count(self) -> int:
        return self.items[0].page_count


@dataclass(frozen=True)
class LetterQuestion:
    question_id: str
    letter: Letter
    type: str
    kind: str
    params: dict[str, str | int]
    per_page: tuple[Question | None, ...]  # aligned with letter.items
    answerable: bool
    reason: str | None
    answer: Any
    withheld_answer: Any
    withheld_pages: tuple[int, ...]
    distractors: tuple[str, ...]  # printed texts of other roles on the provided pages
    label_tier: str | None = None

    def to_row_question(self) -> dict[str, Any]:
        """The fields the 2C scorer reads (``answers.score_question``)."""
        return {"kind": self.kind, "answer": self.answer, "answerable": self.answerable}


def _key(q: Question) -> tuple[str, str]:
    return q.type, json.dumps(q.params, sort_keys=True)


def _single(item: Item, questions: Sequence[Question]) -> list[LetterQuestion]:
    letter = Letter(
        letter_id=item.item_id,
        notice_id=item.notice_id,
        split=item.split,
        source=report_source(item.source, item.label_tier),
        layout=item.layout,
        condition=item.condition,
        page_set="single",
        items=(item,),
    )
    return [
        LetterQuestion(
            question_id=q.question_id,
            letter=letter,
            type=q.type,
            kind=q.kind,
            params=dict(q.params),
            per_page=(q,),
            answerable=q.answerable,
            reason=q.unanswerable_reason,
            answer=q.answer,
            withheld_answer=q.withheld_answer,
            withheld_pages=q.withheld_pages,
            distractors=tuple(d.text for d in q.distractors),
            label_tier=q.label_tier,
        )
        for q in sorted(questions, key=lambda q: q.question_id)
    ]


def letter_question_id(letter_id: str, qtype: str, params: str) -> str:
    return "l_" + hashlib.sha256(f"{letter_id}|{qtype}|{params}".encode()).hexdigest()[:12]


def _reason(questions: Sequence[Question]) -> str:
    reasons = {q.unanswerable_reason for q in questions if q.unanswerable_reason}
    visible = [r for r in reasons if r in ("cut_off", "out_of_frame")]
    if visible:
        return min(visible, key=RANK.__getitem__)
    forced = [r for r in FORCED if r in reasons]
    if forced:
        return forced[0]
    return "other_page"


def _all_pages(
    items: Sequence[Item], by_item: Mapping[str, Sequence[Question]]
) -> list[LetterQuestion]:
    first = items[0]
    letter = Letter(
        letter_id=f"{first.notice_id}/{first.source}/all",
        notice_id=first.notice_id,
        split=first.split,
        source=first.source,
        layout=first.layout,
        condition="all_pages",
        page_set="all",
        items=tuple(items),
    )
    groups: dict[tuple[str, str], list[Question | None]] = defaultdict(lambda: [None] * len(items))
    for n, item in enumerate(items):
        for q in by_item.get(item.item_id, []):
            groups[_key(q)][n] = q
    out = []
    for (qtype, params), per_page in sorted(groups.items()):
        present = [q for q in per_page if q is not None]
        answerable = [q for q in present if q.answerable]
        withheld = sorted({p for q in present for p in q.withheld_pages})
        model = answerable[0] if answerable else present[0]
        out.append(
            LetterQuestion(
                question_id=letter_question_id(letter.letter_id, qtype, params),
                letter=letter,
                type=qtype,
                kind=model.kind,
                params=dict(model.params),
                per_page=tuple(per_page),
                answerable=bool(answerable),
                reason=None if answerable else _reason(present),
                answer=model.answer if answerable else None,
                withheld_answer=None if answerable else model.withheld_answer,
                withheld_pages=() if answerable else tuple(withheld),
                distractors=tuple(sorted({d.text for q in present for d in q.distractors})),
            )
        )
    return out


def build_letters(
    items: Iterable[Item], questions: Mapping[str, Sequence[Question]]
) -> list[LetterQuestion]:
    """Every letter question of a split: single pages, then all-pages letters."""
    items = sorted(items, key=lambda i: i.item_id)
    out: list[LetterQuestion] = []
    for item in items:
        out += _single(item, questions.get(item.item_id, []))
    by_notice: dict[tuple[str, str], dict[int, Item]] = defaultdict(dict)
    for item in items:
        if item.source in ALL_PAGES_SOURCES:
            by_notice[(item.notice_id, item.source)][item.page] = item
    for (_, _), pages in sorted(by_notice.items()):
        count = next(iter(pages.values())).page_count
        if sorted(pages) != list(range(count)):
            continue
        out += _all_pages([pages[p] for p in range(count)], questions)
    return out
