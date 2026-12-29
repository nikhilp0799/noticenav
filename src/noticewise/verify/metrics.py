"""Scored rows of letters and the Step 7 metrics (plan section 4).

Every letter question is scored twice, by the frozen 2C scorer (``evals/answers.py``):

- **baseline:** on a single page, Step 3's own answer (``evals/metrics.score_one``, so its
  rows equal the Step 3 rows); on several pages, the declared merge: the highest-confidence
  stated answer, ties to the earlier page. Baselines keep their frozen tau.
- **verified:** the answer record of ``verifier.answer_question``.

Rows are ``evals.metrics.Row`` so Step 3's summaries and notice-resampled intervals apply
unchanged. ``Scored`` adds what only Step 7 measures: the status, cross-role answers, the
page hint, rejections, retries, false rejections and conflicts.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, replace
from typing import Any, Final, Literal

from noticewise.evals.answering import answer as step3_answer
from noticewise.evals.answers import InvalidAnswerError, normalize, score
from noticewise.evals.metrics import (
    Row,
    score_one,
    summarize,
    with_interval,
    with_policy,
)
from noticewise.verify.letters import LetterQuestion
from noticewise.verify.schema import AnswerRecord
from noticewise.vision.schema import Extraction

System = Literal["baseline", "verified"]
INTERVALS: Final = ("wrong_deadlines_stated", "deadline_accuracy", "accuracy", "confidently_wrong")


@dataclass(frozen=True)
class Scored:
    row: Row
    system: System
    page_set: str
    group: str
    status: str | None = None
    cross_role: bool = False
    hint_page: int | None = None
    hint_ok: bool | None = None
    rejections: tuple[str, ...] = ()  # failed check codes of first answers
    retries: int = 0
    retry_outcomes: tuple[str, ...] = ()  # fixed, abstained, still_wrong
    false_rejection: bool = False
    retry_seconds: float = 0.0

    def to_json(self) -> dict[str, Any]:
        data = asdict(self)
        data["row"] = self.row.to_json()
        return data

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Scored:
        fields = {**data}
        fields["row"] = Row.from_json(data["row"])
        for key in ("rejections", "retry_outcomes"):
            fields[key] = tuple(data[key])
        return cls(**fields)


def printed_key(kind: str, value: Any) -> str | None:
    """A value as it could be printed: a deadline answer by its date only."""
    if kind == "deadline":
        value = value.get("date") if isinstance(value, dict) else value
        kind = "date"
    try:
        return json.dumps(normalize(kind, value), sort_keys=True, default=list)  # type: ignore[arg-type]
    except (InvalidAnswerError, TypeError, ValueError):
        return None


def cross_role(lq: LetterQuestion, row: Row) -> bool:
    """A stated, not correct value that equals a printed value of another role."""
    if not row.stated or row.outcome == "correct":
        return False
    key = printed_key(row.kind, row.prediction)
    if key is None:
        return False
    return key in {printed_key(row.kind, d) for d in lq.distractors} - {None}


def _row(lq: LetterQuestion, prediction: Any, confidence: float | None) -> Row:
    s = score(lq.kind, lq.answer, lq.answerable, prediction)  # type: ignore[arg-type]
    letter = lq.letter
    return Row(
        question_id=lq.question_id,
        item_id=letter.letter_id,
        notice_id=letter.notice_id,
        split=letter.split,
        source=letter.source,
        condition=letter.condition,
        layout=letter.layout,
        type=lq.type,
        kind=lq.kind,
        answerable=lq.answerable,
        unanswerable_reason=lq.reason,
        prediction=prediction,
        confidence=confidence,
        outcome=s.outcome,
        dangerous=s.dangerous,
        credit=s.credit,
        date_ok=s.parts.get("date"),
        type_ok=s.parts.get("deadline_type"),
        iou=None,
        box=None,
    )


def baseline_row(
    lq: LetterQuestion, extractions: dict[str, Extraction], tau: float, group: str
) -> Scored:
    if lq.letter.page_set == "single":
        q = lq.per_page[0]
        if q is None:  # pragma: no cover - single-page letters are built from questions
            raise ValueError("a single-page letter question has its page question")
        row = score_one(q, extractions[lq.letter.items[0].item_id])
        row = replace(row, source=lq.letter.source)
        if q.label_tier == "value_only":
            row = replace(row, iou=None)
    else:
        stated = []
        for n, (item, q) in enumerate(zip(lq.letter.items, lq.per_page, strict=True)):
            if q is None:
                continue
            a = step3_answer(q, extractions[item.item_id])
            if a.prediction is not None:
                stated.append((a.confidence or 0.0, -n, a))
        best = max(stated, key=lambda s: s[:2])[2] if stated else None
        prediction = None if best is None else best.prediction
        row = _row(lq, prediction, None if best is None else best.confidence)
    row = with_policy(row, tau)
    return Scored(row, "baseline", lq.letter.page_set, group, cross_role=cross_role(lq, row))


def _correct(lq: LetterQuestion, prediction: Any) -> bool:
    if prediction is None:
        return False
    return score(lq.kind, lq.answer, lq.answerable, prediction).outcome == "correct"  # type: ignore[arg-type]


def verified_row(lq: LetterQuestion, record: AnswerRecord, group: str) -> Scored:
    stated = record.status == "answered"
    row = _row(lq, record.prediction if stated else None, record.confidence if stated else None)
    rejections, outcomes = [], []
    false_rejection = False
    seconds = 0.0
    for c in record.candidates:
        if c.accepted:
            continue
        rejections.append(next((x.detail or x.name for x in c.checks if not x.passed), "?"))
        name = next((x.name for x in c.checks if not x.passed), "?")
        rejections[-1] = f"{name}:{rejections[-1]}"
        false_rejection |= _correct(lq, c.prediction)
        if c.retry is not None:
            if not c.retry.cache_hit:
                seconds += c.retry.latency_s
            if not c.retry.accepted:
                outcomes.append("abstained")
            elif _correct(lq, c.retry.prediction):
                outcomes.append("fixed")
            else:
                outcomes.append("still_wrong")
    hint_ok = None
    if record.status == "not_on_pages" and lq.reason == "other_page":
        hint_ok = record.hint_page is not None and record.hint_page in lq.withheld_pages
    return Scored(
        row,
        "verified",
        lq.letter.page_set,
        group,
        status=record.status,
        cross_role=cross_role(lq, row),
        hint_page=record.hint_page,
        hint_ok=hint_ok,
        rejections=tuple(rejections),
        retries=record.retries,
        retry_outcomes=tuple(outcomes),
        false_rejection=false_rejection,
        retry_seconds=round(seconds, 3),
    )


# ------------------------------------------------------------------------- summaries


def _rate(num: float, den: int) -> float | None:
    return round(num / den, 4) if den else None


def extras(scored: Sequence[Scored]) -> dict[str, Any]:
    """The Step 7 columns of one group of rows."""
    rows = [s.row for s in scored]
    other_page = [s for s in scored if s.row.unanswerable_reason == "other_page"]
    not_on_pages = [
        s
        for s in other_page
        if (s.status == "not_on_pages") or (s.system == "baseline" and not s.row.stated)
    ]
    hinted = [s for s in other_page if s.hint_ok is not None]
    letters = {s.row.item_id for s in scored}
    rejections = Counter(r.split(":")[0] for s in scored for r in s.rejections)
    rejection_codes = Counter(r for s in scored for r in s.rejections)
    outcomes = Counter(o for s in scored for o in s.retry_outcomes)
    statuses = Counter(s.status for s in scored if s.status is not None)
    stated = [s for s in scored if s.row.stated]
    return {
        "questions": len(scored),
        "letters": len(letters),
        "cross_role": sum(s.cross_role for s in scored),
        "cross_role_rate": _rate(sum(s.cross_role for s in scored), len(rows)),
        "cross_role_deadlines": sum(s.cross_role for s in scored if s.row.deadline),
        "other_page_questions": len(other_page),
        "other_page_not_on_pages": len(not_on_pages),
        "other_page_not_on_pages_rate": _rate(len(not_on_pages), len(other_page)),
        "hint_ok": sum(bool(s.hint_ok) for s in hinted),
        "hinted": len(hinted),
        "hint_accuracy": _rate(sum(bool(s.hint_ok) for s in hinted), len(hinted)),
        "statuses": dict(sorted(statuses.items())),
        "rejections_by_check": dict(sorted(rejections.items())),
        "rejections_by_code": dict(sorted(rejection_codes.items())),
        "retries": sum(s.retries for s in scored),
        "retry_outcomes": {k: outcomes[k] for k in ("fixed", "abstained", "still_wrong")},
        "false_rejections": sum(s.false_rejection for s in scored),
        "conflicts": statuses.get("conflict", 0),
        "retries_per_letter": _rate(sum(s.retries for s in scored), len(letters)),
        "retry_seconds": round(sum(s.retry_seconds for s in scored), 1),
        "stated": len(stated),
    }


def summary(
    scored: Sequence[Scored], *, confident: float, resamples: int, seed: int, level: float
) -> dict[str, Any]:
    rows = [s.row for s in scored]
    return {
        "metrics": summarize(rows, confident),
        "intervals": {
            name: with_interval(
                rows, name, confident=confident, resamples=resamples, seed=seed, level=level
            )
            for name in INTERVALS
        },
        "extras": extras(scored),
    }


def group_by(scored: Iterable[Scored], *keys: str) -> dict[tuple[str, ...], list[Scored]]:
    out: dict[tuple[str, ...], list[Scored]] = {}
    for s in scored:
        key = tuple(
            str(getattr(s.row, k)) if hasattr(s.row, k) else str(getattr(s, k)) for k in keys
        )
        out.setdefault(key, []).append(s)
    return dict(sorted(out.items()))
