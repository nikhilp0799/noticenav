"""The page hint of a "not on the pages provided" answer (decision 5).

- **Table:** for each role and page count, how often each page index holds the role in
  train ground truth. Train only: val and test never shape a hint.
- **Provided pages** are identified from the "Page k of n" printed on them and read by
  OCR, never from the dataset. If any provided page's number is unreadable, or the numbers
  disagree on n, the hint is the first page of the letter.
- **Hint:** the page index that most often holds the role for that page count, leaving out
  the pages already provided; ties go to the earlier page. A page count train never saw
  (layout G has three pages, every train layout one or two) uses every train notice. No
  page left means no hint.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Final

from noticewise.data.photos.ingest import notice_fields
from noticewise.data.schema import Notice

FIRST_PAGE: Final = 0
QUESTION_ROLES: Final = {
    "response_deadline": "response_deadline",
    "hearing_request_deadline": "hearing_request_deadline",
    "income_on_file": "monthly_income_on_file",
    "income_limit": "monthly_income_limit",
    "premium": "monthly_premium",
    "case_number": "case_number",
    "office_phone": "office_phone",
    "ssn": "ssn",
    "requested_documents": "requested_document",
    "item_deadline": "item_deadline",
    "earliest_item_deadline": "item_deadline",
}


@dataclass(frozen=True)
class HintTable:
    by_count: dict[tuple[str, int], Counter[int]]
    overall: dict[str, Counter[int]]

    def ranked(self, role: str, page_count: int | None) -> list[int]:
        counts = self.by_count.get((role, page_count)) if page_count is not None else None
        if not counts:
            counts = self.overall.get(role, Counter())
        return [p for p, _ in sorted(counts.items(), key=lambda pc: (-pc[1], pc[0]))]


def hint_table(train_notices: Iterable[Notice]) -> HintTable:
    by_count: dict[tuple[str, int], Counter[int]] = defaultdict(Counter)
    overall: dict[str, Counter[int]] = defaultdict(Counter)
    for notice in train_notices:
        for _, role, f in notice_fields(notice):
            for page in sorted({b.page for b in f.boxes}):
                by_count[(role, notice.page_count)][page] += 1
                overall[role][page] += 1
    return HintTable(dict(by_count), dict(overall))


def choose_hint(
    table: HintTable, question_type: str, printed: Sequence[tuple[int, int] | None]
) -> int | None:
    """0-based page to check, from the printed page numbers of the provided pages."""
    if not printed or any(p is None for p in printed) or len({p[1] for p in printed if p}) != 1:
        return FIRST_PAGE
    count = printed[0][1] if printed[0] else None
    provided = {p[0] - 1 for p in printed if p}
    role = QUESTION_ROLES.get(question_type)
    if role is None:
        return FIRST_PAGE
    for page in table.ranked(role, count):
        if page not in provided and (count is None or page < count):
            return page
    if count is not None:  # the role is unseen at this count: the first page not provided
        rest = [p for p in range(count) if p not in provided]
        return rest[0] if rest else None
    return None  # pragma: no cover - count is known whenever printed numbers are
