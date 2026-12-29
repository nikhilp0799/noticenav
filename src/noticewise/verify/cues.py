"""Role tagging: every date, amount, ID and phone number on a page, with its 2A role.

The evidence is the printed words around a value, never a model (decision 2):

- **Values** are found in pipeline A's frozen Tesseract lines with fixed patterns and the
  2C normalisers (``evals/answers.py``), so "Dec 4, 2026" and "12/04/2026" are one date.
- **Context** of a value: the words before it on its line (cut at an earlier value of the
  same kind), the nearest other line on the same visual row to its left (Tesseract splits
  some table rows in two), then up to ``lines_above`` lines above it. Tesseract's block numbers are
  not in the cached OCR, so "above" is geometric: the nearest line whose bottom is within
  ``max_gap_lines`` median line heights of the line below and which overlaps the value's
  line horizontally. A line holding a value of the same kind straight above this one is a
  row of the same table column: it is passed over, so a column header still counts.
- **Role:** the cue table's phrases for the value's kind are searched in the context; the
  nearest one (the latest end) wins, and on a tie the longest. No phrase gives the role
  ``unknown``, which the verifier treats as a rejection.
- **Column headers** (the ``due`` phrases) give a date the role ``due``, resolved per page:
  a response deadline when every ``due`` date on the page is the same date, else an item
  deadline. Two train layouts print a column of due dates under the same header words: one
  repeats the response deadline, the other gives each item its own date.
- **Deadline type:** received-by and postmarked-by word stems in the context, the rest of
  the value's line after it (cut at the next value of the same kind) included.

Nothing here logs or raises with a value from the page (the letter rule).
"""

from __future__ import annotations

import re
import statistics
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Final, Literal

from noticewise.evals.answers import (
    InvalidAnswerError,
    normalize_date,
    normalize_id,
    normalize_money,
    normalize_phone,
)
from noticewise.verify.config import DUE, Context, CueTable, ValueKind
from noticewise.vision.ocr import Line
from noticewise.vision.schema import Box, union_box

UNKNOWN: Final = "unknown"
DeadlineType = Literal["received_by", "postmarked_by"]

_MONTHS: Final = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
    r"|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"
)
PATTERNS: Final[dict[ValueKind, re.Pattern[str]]] = {
    "date": re.compile(
        rf"\b{_MONTHS}\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+\d{{4}}(?!\d)"
        r"|(?<![\d/])\d{1,2}/\d{1,2}/\d{4}(?!\d)"
        r"|(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)",
        re.IGNORECASE,
    ),
    "money": re.compile(r"\$\s?\d[\d,]*(?:\.\d{2})?(?![\d,])"),
    "phone": re.compile(r"(?<!\d)(?:\(\d{3}\)\s?|\d{3}[-.\s])\d{3}[-.]\d{4}(?!\d)"),
    "id": re.compile(r"(?<![A-Za-z0-9-])[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*(?![A-Za-z0-9-])"),
}
SSN_RE: Final = re.compile(r"(?<![\dX])[\dX]{3}-[\dX]{2}-\d{4}(?!\d)")
PAGE_RE: Final = re.compile(r"\bpage\s*([0-9il|]{1,2})\s*of\s*([0-9il|]{1,2})\b", re.IGNORECASE)
ID_MIN_DIGITS: Final = 3
SSN_DIGITS: Final = 9
ORACLE_IOU: Final = 0.3
_NORMALISERS: Final[dict[ValueKind, Callable[[str], str]]] = {
    "date": normalize_date,
    "money": normalize_money,
    "phone": normalize_phone,
    "id": normalize_id,
}
_NON_WORD: Final = re.compile(r"[^0-9a-z]+")


def simplify(text: str) -> str:
    """Lower case, every run of non-alphanumeric characters a single space."""
    return " ".join(_NON_WORD.sub(" ", text.lower()).split())


def digits_of(kind: ValueKind, canonical: str) -> str:
    """The string a fuzzy trace compares: digits (letters too for an ID)."""
    if kind == "id":
        return canonical
    return re.sub(r"\D", "", canonical)


def canonical(kind: ValueKind, text: str) -> str | None:
    """The 2C canonical form of ``text`` as a value of ``kind``, or None."""
    try:
        return str(_NORMALISERS[kind](text))
    except InvalidAnswerError:
        return None


# ------------------------------------------------------------------------- values


@dataclass(frozen=True)
class Occurrence:
    """One printed value on one OCR line (pixels of the OCR'd image)."""

    line_id: int
    kind: ValueKind
    text: str
    canonical: str
    first_word: int
    last_word: int  # inclusive
    box: Box

    @property
    def digits(self) -> str:
        return digits_of(self.kind, self.canonical)


def _word_spans(line: Line) -> tuple[str, list[tuple[int, int]]]:
    text, spans, pos = "", [], 0
    for i, w in enumerate(line.words):
        if i:
            text += " "
            pos += 1
        spans.append((pos, pos + len(w.text)))
        text += w.text
        pos += len(w.text)
    return text, spans


def _is_id(token: str) -> bool:
    digits = sum(c.isdigit() for c in token)
    return digits >= ID_MIN_DIGITS and any(c.isalpha() for c in token) and not SSN_RE.match(token)


def find_values(line: Line) -> list[Occurrence]:
    """Every date, amount, ID and phone number on one line, in reading order."""
    text, spans = _word_spans(line)
    out: list[Occurrence] = []
    taken: list[tuple[int, int]] = []
    for kind in ("date", "money", "phone", "id"):
        for m in PATTERNS[kind].finditer(text):
            start, end = m.span()
            if any(start < b and end > a for a, b in taken):
                continue
            raw = m.group(0)
            if kind == "id" and not _is_id(raw):
                continue
            value = canonical(kind, raw)
            if value is None:
                continue
            words = [i for i, (a, b) in enumerate(spans) if a < end and b > start]
            if not words:  # pragma: no cover - a match always covers a word
                continue
            box = union_box([line.words[i].box for i in words])
            if box is None:  # pragma: no cover
                continue
            taken.append((start, end))
            out.append(Occurrence(line.line_id, kind, raw, value, words[0], words[-1], box))
    return sorted(out, key=lambda o: (o.first_word, o.last_word))


def find_ssns(lines: Sequence[Line]) -> list[str]:
    """Digits of every fully printed SSN on the page (masked ones are skipped)."""
    out = []
    for line in lines:
        for m in SSN_RE.finditer(line.text):
            digits = re.sub(r"\D", "", m.group(0))
            if len(digits) == SSN_DIGITS:
                out.append(digits)
    return out


def printed_page(lines: Sequence[Line]) -> tuple[int, int] | None:
    """The printed "Page k of n" of a page, read by OCR, if it is readable and unique."""
    found = set()
    for line in lines:
        for m in PAGE_RE.finditer(line.text):
            k, n = (int(g.translate(str.maketrans("il|", "111"))) for g in m.groups())
            if 1 <= k <= n:
                found.add((k, n))
    return found.pop() if len(found) == 1 else None


# ------------------------------------------------------------------------- context


@dataclass(frozen=True)
class Tagged:
    """A value with its role and the words that decided it."""

    occurrence: Occurrence
    role: str
    cue: str | None  # the phrase that decided the role
    context: str  # simplified words before the value (lines above, then its line)
    after: str  # simplified rest of its line, for deadline-type cues
    types: frozenset[DeadlineType] = frozenset()


@dataclass(frozen=True)
class PageRoles:
    """Everything the verifier knows about one page from its OCR."""

    lines: tuple[Line, ...]
    tagged: tuple[Tagged, ...]
    printed: tuple[int, int] | None
    ssns: tuple[str, ...]
    page_types: frozenset[DeadlineType] = field(default=frozenset())

    def of_kind(self, kind: ValueKind) -> list[Tagged]:
        return [t for t in self.tagged if t.occurrence.kind == kind]

    def has_role(self, roles: Iterable[str]) -> bool:
        wanted = set(roles)
        return any(t.role in wanted for t in self.tagged)


def _height(lines: Sequence[Line]) -> float:
    heights = [line.box[3] - line.box[1] for line in lines]
    return statistics.median(heights) if heights else 1.0


def _overlaps(a: tuple[float, float], b: tuple[float, float]) -> bool:
    return min(a[1], b[1]) - max(a[0], b[0]) > 0


def _centre(box: Box) -> float:
    return (box[1] + box[3]) / 2


def lines_above(
    occ: Occurrence,
    line: Line,
    lines: Sequence[Line],
    values: Mapping[int, list[Occurrence]],
    ctx: Context,
    height: float,
) -> list[Line]:
    """The lines above a value (nearest first), passing over rows of its own column.

    A line is above when its centre is at least half a line height higher and its bottom
    is higher than the bottom of the line below it (Tesseract boxes of wrapped lines
    overlap); it must be within ``max_gap_lines`` line heights, centre to centre, plus one.
    """
    span = (line.box[0], occ.box[2])
    out: list[Line] = []
    below = line.box
    seen = {line.line_id}
    for _ in range(ctx.max_walk):
        centre = _centre(below)
        candidates = [
            x
            for x in lines
            if x.line_id not in seen
            and _centre(x.box) < centre - height / 2
            and x.box[3] < below[3]
            and centre - _centre(x.box) <= (ctx.max_gap_lines + 1) * height
            and _overlaps(span, (x.box[0], x.box[2]))
        ]
        if not candidates:
            break
        nearest = max(candidates, key=lambda x: (_centre(x.box), x.line_id))
        seen.add(nearest.line_id)
        below = nearest.box
        same_column = any(
            o.kind == occ.kind and _overlaps((o.box[0], o.box[2]), (occ.box[0], occ.box[2]))
            for o in values.get(nearest.line_id, [])
        )
        if same_column:
            continue
        out.append(nearest)
        if len(out) >= ctx.lines_above:
            break
    return out


def line_left(
    occ: Occurrence, line: Line, lines: Sequence[Line], values: Mapping[int, list[Occurrence]]
) -> str:
    """Text of the nearest other line on the same visual row, left of the value (Tesseract
    splits some table rows into a label line and a value line). Cut after its last value
    of the same kind."""
    own = min(line.box[3] - line.box[1], occ.box[3] - occ.box[1])
    left = [
        x
        for x in lines
        if x.line_id != line.line_id
        and x.box[2] <= occ.box[0]
        and min(x.box[3], occ.box[3]) - max(x.box[1], occ.box[1]) >= own / 2
    ]
    if not left:
        return ""
    nearest = max(left, key=lambda x: (x.box[2], x.line_id))
    same = [o for o in values.get(nearest.line_id, []) if o.kind == occ.kind]
    start = max((o.last_word + 1 for o in same), default=0)
    return _words(nearest, start, len(nearest.words))


def _words(line: Line, first: int, last: int) -> str:
    return " ".join(w.text for w in line.words[first:last])


def contexts(
    occ: Occurrence,
    line: Line,
    lines: Sequence[Line],
    values: Mapping[int, list[Occurrence]],
    ctx: Context,
    height: float,
) -> tuple[str, str]:
    """(words before the value, rest of its line), both simplified."""
    same = [o for o in values.get(line.line_id, []) if o.kind == occ.kind and o != occ]
    before = [o for o in same if o.last_word < occ.first_word]
    after = [o for o in same if o.first_word > occ.last_word]
    start = max((o.last_word + 1 for o in before), default=0)
    end = min((o.first_word for o in after), default=len(line.words))
    prefix = _words(line, start, occ.first_word)
    above = [] if before else lines_above(occ, line, lines, values, ctx, height)
    left = "" if before else line_left(occ, line, lines, values)
    parts = [x.text for x in reversed(above)] + [left, prefix]
    return simplify(" ".join(parts)), simplify(_words(line, occ.last_word + 1, end))


# ------------------------------------------------------------------------- roles


def _phrase_re(phrase: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![0-9a-z]){re.escape(simplify(phrase))}(?![0-9a-z])")


def nearest_cue(text: str, table: Mapping[str, Sequence[str]]) -> tuple[str, str] | None:
    """(role, phrase) of the cue that ends last in ``text``; ties go to the longest."""
    best: tuple[int, int, str, str] | None = None
    for role, phrases in sorted(table.items()):
        for phrase in phrases:
            for m in _phrase_re(phrase).finditer(text):
                key = (m.end(), m.end() - m.start(), role, phrase)
                if best is None or key[:2] > best[:2]:
                    best = key
    return None if best is None else (best[2], best[3])


def types_in(text: str, cues: CueTable) -> frozenset[DeadlineType]:
    out: set[DeadlineType] = set()
    for stem in cues.received_by:
        if re.search(rf"(?<![0-9a-z]){re.escape(simplify(stem))}", text):
            out.add("received_by")
    for stem in cues.postmarked_by:
        if re.search(rf"(?<![0-9a-z]){re.escape(simplify(stem))}", text):
            out.add("postmarked_by")
    return frozenset(out)


DEADLINE_ROLES: Final = frozenset({"response_deadline", "item_deadline"})


def tag_page(
    lines: Sequence[Line],
    cues: CueTable,
    ctx: Context,
    *,
    roles_override: Callable[[Occurrence], str | None] | None = None,
) -> PageRoles:
    """Tag every value on one page. ``roles_override`` replaces the cue table (the
    oracle-roles ablation): it returns a role, or None for unknown."""
    values = {line.line_id: find_values(line) for line in lines}
    height = _height(lines)
    by_id = {line.line_id: line for line in lines}
    tagged: list[Tagged] = []
    for line_id, occs in values.items():
        for occ in occs:
            before, after = contexts(occ, by_id[line_id], lines, values, ctx, height)
            table = dict(cues.roles[occ.kind])
            if occ.kind == "date":
                table[DUE] = cues.due
            found = nearest_cue(before, table)
            role, cue = found if found is not None else (UNKNOWN, None)
            if roles_override is not None:
                role = roles_override(occ) or UNKNOWN
                cue = None
            tagged.append(Tagged(occ, role, cue, before, after))
    tagged = _resolve_due(tagged)
    with_types = [
        Tagged(
            t.occurrence,
            t.role,
            t.cue,
            t.context,
            t.after,
            types_in(f"{t.context} {t.after}", cues) if t.role in DEADLINE_ROLES else frozenset(),
        )
        for t in tagged
    ]
    page_types: set[DeadlineType] = set()
    for t in with_types:
        page_types |= t.types
    return PageRoles(
        tuple(lines),
        tuple(with_types),
        printed_page(lines),
        tuple(find_ssns(lines)),
        frozenset(page_types),
    )


def _resolve_due(tagged: list[Tagged]) -> list[Tagged]:
    due = [t for t in tagged if t.role == DUE]
    if not due:
        return tagged
    same = len({t.occurrence.canonical for t in due}) == 1
    role = "response_deadline" if same else "item_deadline"
    return [
        Tagged(t.occurrence, role, t.cue, t.context, t.after) if t.role == DUE else t
        for t in tagged
    ]


# ------------------------------------------------------------------------- oracle roles

ROLE_KINDS: Final[dict[str, ValueKind]] = {
    **dict.fromkeys(
        (
            "response_deadline",
            "hearing_request_deadline",
            "coverage_end_date",
            "notice_date",
            "printed_date",
            "date_of_birth",
            "item_deadline",
        ),
        "date",
    ),
    **dict.fromkeys(("monthly_income_on_file", "monthly_income_limit", "monthly_premium"), "money"),
    **dict.fromkeys(("case_number", "reference_id", "form_number"), "id"),
    **dict.fromkeys(("office_phone", "tty_phone", "language_line_phone"), "phone"),
}


def box_iou(a: Box, b: Box) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def truth_roles(
    fields: Iterable[tuple[str, Box]], to_original: Callable[[Box], Box]
) -> Callable[[Occurrence], str | None]:
    """The ground-truth role of an OCR occurrence: the field of the same kind whose box
    overlaps it best (IoU at least ``ORACLE_IOU``), else None. ``fields`` are (role, box in
    original-image pixels); ``to_original`` maps an OCR box there."""
    known = [(role, box) for role, box in fields if role in ROLE_KINDS]

    def role_of(occ: Occurrence) -> str | None:
        box = to_original(occ.box)
        scored = [(box_iou(box, b), role) for role, b in known if ROLE_KINDS[role] == occ.kind]
        best = max(scored, default=None)
        return best[1] if best is not None and best[0] >= ORACLE_IOU else None

    return role_of
