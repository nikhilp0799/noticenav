"""Page-aware answering and the source verifier (plan section 2, decisions 3-5).

For one letter question:

1. **Candidates:** each provided page's Step 3 answer (``evals/answering.py``, unchanged)
   from that page's frozen extraction.
2. **Verify** each stated candidate (``check``): the value must be printed on that page
   (trace), at an occurrence whose role the question allows (role); a response deadline's
   type must match the received-by or postmarked-by cue (type). Requested documents are
   traced only, by fuzzy text match; a full SSN is traced only.
3. **Rejected:** one corrective retry on that page, verified again (``retry.py``).
4. **Accepted** answers with one value merge; different values are a conflict.
5. **Nothing accepted:** "not on the pages provided" with a page hint when no provided page
   holds an occurrence of the asked-for role, else "unverified".
6. **Tau** applies last, to accepted answers.

The verifier never supplies a value: it accepts or rejects the model's (decision 3). Its
checks record codes, never values, and nothing here logs (the letter rule).
"""

from __future__ import annotations

import difflib
import itertools
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Final, Protocol

from noticewise.data.dataset.schema import Item, Question
from noticewise.evals.answering import answer as step3_answer
from noticewise.evals.answers import InvalidAnswerError, normalize, normalize_document
from noticewise.verify.config import TraceMode, ValueKind
from noticewise.verify.cues import (
    UNKNOWN,
    DeadlineType,
    PageRoles,
    Tagged,
    canonical,
    digits_of,
    simplify,
)
from noticewise.verify.hints import HintTable, choose_hint
from noticewise.verify.letters import LetterQuestion
from noticewise.verify.schema import AnswerRecord, Candidate, Check, RetryRecord, Source, Status
from noticewise.vision.schema import Box, Extraction

ALLOWED_ROLES: Final[dict[str, frozenset[str]]] = {
    "response_deadline": frozenset({"response_deadline"}),
    "hearing_request_deadline": frozenset({"hearing_request_deadline"}),
    "income_on_file": frozenset({"monthly_income_on_file"}),
    "income_limit": frozenset({"monthly_income_limit"}),
    "premium": frozenset({"monthly_premium"}),
    "case_number": frozenset({"case_number"}),
    "office_phone": frozenset({"office_phone"}),
    "item_deadline": frozenset({"item_deadline"}),
    "earliest_item_deadline": frozenset({"item_deadline", "response_deadline"}),
}
VALUE_KINDS: Final[dict[str, ValueKind]] = {
    "response_deadline": "date",
    "hearing_request_deadline": "date",
    "income_on_file": "money",
    "income_limit": "money",
    "premium": "money",
    "case_number": "id",
    "office_phone": "phone",
    "item_deadline": "date",
    "earliest_item_deadline": "date",
}
# Question types whose answer is one extracted field, so a retry can ask for it alone.
RETRY_FIELDS: Final = {
    "response_deadline": "response_deadline",
    "hearing_request_deadline": "hearing_request_deadline",
    "income_on_file": "income_on_file",
    "income_limit": "income_limit",
    "premium": "premium",
    "case_number": "case_number",
    "office_phone": "office_phone",
}
DOCUMENT_MATCH: Final = 0.85
FUZZY_MIN_CHARS: Final = 12  # "n a" is 0.86 similar to "in a"
CONSERVATIVE_TYPE: Final[DeadlineType] = "received_by"


# ------------------------------------------------------------------------- inputs


@dataclass(frozen=True)
class PageInput:
    """One provided page: its image, its Step 3 question (None if 2C dropped it for this
    image), its frozen extraction and its OCR role map."""

    position: int
    item: Item
    question: Question | None
    extraction: Extraction
    roles: PageRoles
    to_original: Callable[[Box], Box]


class Fallback(Protocol):
    """The text-model fallback (an ablation): asked only where the cue table is silent."""

    def role(self, page: PageInput, tagged: Tagged, roles: Sequence[str]) -> str | None: ...

    def deadline_type(self, page: PageInput, tagged: Tagged) -> DeadlineType | None: ...


@dataclass(frozen=True)
class Feedback:
    """Why a candidate was rejected, for the retry prompt. It holds letter content and goes
    to the local model only."""

    code: str
    field: str
    given: str  # the value as the model gave it
    kind: ValueKind | None
    role: str | None = None  # the role the value was printed with
    cue: str | None = None
    found_type: DeadlineType | None = None


@dataclass(frozen=True)
class RetryOutcome:
    prediction: Any  # None: NOT_ON_PAGE, unreadable or invalid output
    confidence: float | None
    cache_hit: bool
    latency_s: float


RetryFn = Callable[[PageInput, Feedback], RetryOutcome]


@dataclass(frozen=True)
class Settings:
    trace: TraceMode
    tau: float = 0.0
    retry: bool = True
    conservative_type: bool = False
    fallback: Fallback | None = field(default=None, compare=False)


# ------------------------------------------------------------------------- one candidate


@dataclass(frozen=True)
class Verdict:
    accepted: bool
    checks: tuple[Check, ...]
    code: str  # "ok" or the first failed check's code
    prediction: Any  # the value accepted (the conservative ablation may set its type)
    support: Tagged | None = None
    found_type: DeadlineType | None = None


def within_one_edit(a: str, b: str) -> bool:
    if a == b:
        return True
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b, strict=True)) == 1
    short, long = (a, b) if len(a) < len(b) else (b, a)
    return any(long[:i] + long[i + 1 :] == short for i in range(len(long)))


def trace(kind: ValueKind, text: str, page: PageRoles, mode: TraceMode) -> list[Tagged] | None:
    """Occurrences on the page that print ``text`` as a ``kind`` value; None when the text
    is not a value of that kind at all."""
    value = canonical(kind, text)
    if value is None:
        return None
    same_kind = page.of_kind(kind)
    exact = [t for t in same_kind if t.occurrence.canonical == value]
    if exact or mode == "exact":
        return exact
    digits = digits_of(kind, value)
    return [t for t in same_kind if within_one_edit(t.occurrence.digits, digits)]


def _reject(checks: list[Check], code: str, prediction: Any, **kw: Any) -> Verdict:
    return Verdict(False, tuple(checks), code, prediction, **kw)


def _documents_printed(docs: Sequence[str], page: PageRoles) -> bool:
    lines = [simplify(x.text) for x in page.lines]
    windows = lines + [f"{a} {b}" for a, b in itertools.pairwise(lines)]
    for doc in docs:
        target = simplify(normalize_document(doc))
        if not target:
            return False
        n = len(target.split())
        best = 0.0
        for text in windows:
            if f" {target} " in f" {text} ":  # whole words: "n a" is not in "nation and"
                best = 1.0
                break
            if len(target) < FUZZY_MIN_CHARS:  # a short fragment must match exactly
                continue
            words = text.split()
            for size in (n - 1, n, n + 1):
                for i in range(max(1, len(words) - size + 1)):
                    chunk = " ".join(words[i : i + max(size, 1)])
                    best = max(best, difflib.SequenceMatcher(None, target, chunk).ratio())
        if best < DOCUMENT_MATCH:
            return False
    return True


def _type_of(
    supporting: Sequence[Tagged], page: PageInput, settings: Settings
) -> tuple[frozenset[DeadlineType], str]:
    """The deadline types the page states for these occurrences: their own context first,
    then the page's other deadline occurrences."""
    own: set[DeadlineType] = set()
    for t in supporting:
        own |= t.types
    if own:
        return frozenset(own), "own"
    if page.roles.page_types:
        return page.roles.page_types, "page"
    if settings.fallback is not None:
        asked = settings.fallback.deadline_type(page, supporting[0])
        if asked is not None:
            return frozenset({asked}), "fallback"
    return frozenset(), "none"


def check(question_type: str, prediction: Any, page: PageInput, settings: Settings) -> Verdict:
    """Verify one stated candidate on its own page."""
    checks: list[Check] = []
    if question_type == "requested_documents":
        docs = prediction if isinstance(prediction, list) else []
        ok = bool(docs) and _documents_printed([str(d) for d in docs], page.roles)
        checks.append(Check(name="documents", passed=ok, detail="" if ok else "not_printed"))
        return Verdict(ok, tuple(checks), "ok" if ok else "not_printed", prediction)
    if question_type == "ssn":
        digits = "".join(c for c in str(prediction) if c.isdigit())
        ok = digits in page.roles.ssns
        checks.append(Check(name="ssn", passed=ok, detail="" if ok else "not_printed"))
        return Verdict(ok, tuple(checks), "ok" if ok else "not_printed", prediction)
    kind = VALUE_KINDS[question_type]
    allowed = ALLOWED_ROLES[question_type]
    deadline = question_type == "response_deadline"
    text = prediction.get("date") if deadline and isinstance(prediction, dict) else prediction
    found = trace(kind, str(text), page.roles, settings.trace) if text is not None else None
    if found is None:
        checks.append(Check(name="value", passed=False, detail="unreadable"))
        return _reject(checks, "unreadable", prediction)
    checks.append(Check(name="value", passed=True))
    if not found:
        checks.append(Check(name="trace", passed=False, detail="not_printed"))
        return _reject(checks, "not_printed", prediction)
    checks.append(Check(name="trace", passed=True, detail=str(len(found))))
    if settings.fallback is not None:
        resolved = []
        for t in found:
            if t.role == UNKNOWN:
                asked = settings.fallback.role(page, t, sorted(allowed))
                t = Tagged(t.occurrence, asked or UNKNOWN, t.cue, t.context, t.after, t.types)
            resolved.append(t)
        found = resolved
    supporting = [t for t in found if t.role in allowed]
    if not supporting:
        other = next((t for t in found if t.role != UNKNOWN), None)
        code = "wrong_role" if other is not None else "unknown_role"
        detail = other.role if other is not None else UNKNOWN
        checks.append(Check(name="role", passed=False, detail=detail))
        shown = other or found[0]
        return _reject(checks, code, prediction, support=shown)
    checks.append(Check(name="role", passed=True, detail=supporting[0].role))
    if not deadline:
        return Verdict(True, tuple(checks), "ok", prediction, support=supporting[0])
    model_type = prediction.get("deadline_type") if isinstance(prediction, dict) else None
    types, where = _type_of(supporting, page, settings)
    if len(types) == 1:
        (stated,) = types
        if model_type == stated:
            checks.append(Check(name="type", passed=True, detail=where))
            return Verdict(True, tuple(checks), "ok", prediction, support=supporting[0])
        checks.append(Check(name="type", passed=False, detail="mismatch"))
        return _reject(
            checks, "type_mismatch", prediction, support=supporting[0], found_type=stated
        )
    code = "type_no_cue" if not types else "type_both"
    if settings.conservative_type:
        checks.append(Check(name="type", passed=True, detail=f"conservative:{code}"))
        value = {**prediction, "deadline_type": CONSERVATIVE_TYPE}
        return Verdict(True, tuple(checks), "ok", value, support=supporting[0])
    checks.append(Check(name="type", passed=False, detail=code.removeprefix("type_")))
    return _reject(checks, code, prediction, support=supporting[0])


# ------------------------------------------------------------------------- one question


def _given(prediction: Any) -> str:
    if isinstance(prediction, dict):
        return str(prediction.get("date"))
    if isinstance(prediction, list):
        return "; ".join(map(str, prediction))
    return str(prediction)


def _canonical_answer(kind: str, prediction: Any) -> str | None:
    try:
        return json.dumps(normalize(kind, prediction), sort_keys=True, default=list)  # type: ignore[arg-type]
    except (InvalidAnswerError, TypeError):
        return None


def _role_present(question_type: str, pages: Sequence[PageInput], stated: bool) -> bool:
    allowed = ALLOWED_ROLES.get(question_type)
    if allowed is not None:
        return any(p.roles.has_role(allowed) for p in pages)
    if question_type == "ssn":
        return any(p.roles.ssns for p in pages)
    return stated  # requested documents: printed if a page stated some


@dataclass
class _Accepted:
    page: PageInput
    prediction: Any
    confidence: float | None
    verdict: Verdict


def answer_question(
    lq: LetterQuestion,
    pages: Sequence[PageInput],
    settings: Settings,
    hints: HintTable,
    retry: RetryFn | None = None,
) -> AnswerRecord:
    """The verified answer to one letter question (see the module docstring)."""
    candidates: list[Candidate] = []
    accepted: list[_Accepted] = []
    stated_any = False
    for page in pages:
        if page.question is None:
            continue
        cand = step3_answer(page.question, page.extraction)
        if cand.prediction is None:
            continue
        stated_any = True
        verdict = check(lq.type, cand.prediction, page, settings)
        if verdict.accepted:
            accepted.append(_Accepted(page, verdict.prediction, cand.confidence, verdict))
            candidates.append(
                Candidate(
                    page=page.position,
                    item_id=page.item.item_id,
                    prediction=cand.prediction,
                    confidence=cand.confidence,
                    checks=verdict.checks,
                    accepted=True,
                )
            )
            continue
        record = None
        field_name = RETRY_FIELDS.get(lq.type)
        if settings.retry and retry is not None and field_name is not None:
            feedback = Feedback(
                code=verdict.code,
                field=field_name,
                given=_given(cand.prediction),
                kind=VALUE_KINDS.get(lq.type),
                role=verdict.support.role if verdict.support else None,
                cue=verdict.support.cue if verdict.support else None,
                found_type=verdict.found_type,
            )
            outcome = retry(page, feedback)
            again = (
                check(lq.type, outcome.prediction, page, settings)
                if outcome.prediction is not None
                else None
            )
            ok = again is not None and again.accepted
            if ok and again is not None:
                accepted.append(_Accepted(page, again.prediction, outcome.confidence, again))
            record = RetryRecord(
                feedback_code=verdict.code,
                prediction=outcome.prediction,
                confidence=outcome.confidence,
                accepted=ok,
                cache_hit=outcome.cache_hit,
                latency_s=outcome.latency_s,
            )
        candidates.append(
            Candidate(
                page=page.position,
                item_id=page.item.item_id,
                prediction=cand.prediction,
                confidence=cand.confidence,
                checks=verdict.checks,
                accepted=False,
                retry=record,
            )
        )
    base: dict[str, Any] = {
        "letter_id": lq.letter.letter_id,
        "question_id": lq.question_id,
        "type": lq.type,
        "candidates": tuple(candidates),
    }
    if not accepted:
        if _role_present(lq.type, pages, stated_any):
            return AnswerRecord(status="unverified", prediction=None, confidence=None, **base)
        hint = choose_hint(hints, lq.type, [p.roles.printed for p in pages])
        return AnswerRecord(
            status="not_on_pages", prediction=None, confidence=None, hint_page=hint, **base
        )
    values = {_canonical_answer(lq.kind, a.prediction) for a in accepted}
    if len(values) > 1:
        return AnswerRecord(status="conflict", prediction=None, confidence=None, **base)
    best = max(accepted, key=lambda a: (a.confidence or 0.0, -a.page.position))
    confidences = [a.confidence for a in accepted if a.confidence is not None]
    confidence = max(confidences) if confidences else None
    support = best.verdict.support
    source = Source(
        page=best.page.position,
        item_id=best.page.item.item_id,
        box=None if support is None else best.page.to_original(support.occurrence.box),
        role=None if support is None else support.role,
        cue=None if support is None else support.cue,
    )
    status: Status = "answered"
    if settings.tau > 0 and (confidence is None or confidence < settings.tau):
        status = "low_confidence"
    return AnswerRecord(
        status=status,
        prediction=best.prediction if status == "answered" else None,
        confidence=confidence,
        source=source,
        **base,
    )
