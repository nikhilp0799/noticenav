"""The source verifier and page-aware answering (plan section 2, decisions 3-5)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from typing import Any

import pytest

from noticewise.verify.cues import DeadlineType, Tagged
from noticewise.verify.hints import HintTable, choose_hint
from noticewise.verify.letters import Letter, LetterQuestion
from noticewise.verify.verifier import (
    Feedback,
    PageInput,
    RetryOutcome,
    Settings,
    answer_question,
    check,
    trace,
    within_one_edit,
)
from tests.verify.helpers import extraction, item, page, page_input, question, tagged

PAGE_1 = (
    "Westmark Department of Health Coverage Page 1 of 2",
    "Please send us these items by May 4, 2027",
    "we need a few more items. We must receive copies of the",
    "following by May 4, 2027.",
    "Your coverage could end on June 30, 2027.",
    "Questions? Call us at (802) 555-0141. If you are deaf use TTY (802) 555-0184.",
)
PAGE_2 = (
    "Westmark Department of Health Coverage Page 2 of 2",
    "Monthly household income we have on file $1,405.56",
    "You have the right to ask for a fair hearing. We must receive your request by",
    "July 13, 2027.",
)
HINTS = HintTable(
    by_count={("response_deadline", 2): Counter({0: 30}), ("ssn", 2): Counter({1: 3})},
    overall={"response_deadline": Counter({0: 30})},
)
RESPONSE = {"date": "2027-05-04", "deadline_type": "received_by"}


def test_one_edit() -> None:
    assert within_one_edit("20270504", "20270504")
    assert within_one_edit("20270504", "20270594")
    assert within_one_edit("2027054", "20270504")
    assert not within_one_edit("20270504", "20270599")
    assert not within_one_edit("2027", "202705")


def test_trace_exact_and_fuzzy() -> None:
    roles = tagged(page("Respond by May 4, 2027", "Ask by May 9, 2027"))
    assert [t.role for t in trace("date", "05/04/2027", roles, "exact") or []] == [
        "response_deadline"
    ]
    assert trace("date", "May 5, 2027", roles, "exact") == []
    assert trace("date", "May 5, 2027", roles, "fuzzy")  # one digit off: an OCR slip
    assert trace("date", "not a date", roles, "exact") is None
    twice = tagged(page("Respond by May 4, 2027", "Ask for a fair hearing by May 4, 2027"))
    assert {t.role for t in trace("date", "May 4, 2027", twice, "exact") or []} == {
        "response_deadline",
        "hearing_request_deadline",
    }


def _page(lines: Sequence[str], **values: str) -> PageInput:
    it = item()
    q = question(it, "response_deadline", "deadline", RESPONSE)
    return page_input(0, it, q, extraction(it.item_id, values), page(*lines))


@pytest.mark.parametrize(
    ("prediction", "accepted", "code"),
    [
        ({"date": "May 4, 2027", "deadline_type": "received_by"}, True, "ok"),
        ({"date": "July 13, 2027", "deadline_type": "received_by"}, False, "not_printed"),
        ({"date": "June 30, 2027", "deadline_type": "received_by"}, False, "wrong_role"),
        ({"date": "May 4, 2027", "deadline_type": "postmarked_by"}, False, "type_mismatch"),
        ({"date": "May 4, 2027", "deadline_type": None}, False, "type_mismatch"),
        ({"date": "May 4, 207", "deadline_type": "received_by"}, False, "unreadable"),
    ],
)
def test_check_a_response_deadline(prediction: dict[str, Any], accepted: bool, code: str) -> None:
    verdict = check("response_deadline", prediction, _page(PAGE_1), Settings(trace="exact"))
    assert (verdict.accepted, verdict.code) == (accepted, code)
    if code == "wrong_role":
        assert verdict.support is not None
        assert verdict.support.role == "coverage_end_date"
        assert next(c for c in verdict.checks if c.name == "role").detail == "coverage_end_date"
    if code == "type_mismatch":
        assert verdict.found_type == "received_by"


def test_a_deadline_type_needs_a_cue() -> None:
    prediction = {"date": "May 4, 2027", "deadline_type": "received_by"}
    bare = ("Respond by May 4, 2027",)
    verdict = check("response_deadline", prediction, _page(bare), Settings(trace="exact"))
    assert (verdict.accepted, verdict.code) == (False, "type_no_cue")
    both = ("We must receive it or have it postmarked. Respond by May 4, 2027",)
    verdict = check("response_deadline", prediction, _page(both), Settings(trace="exact"))
    assert verdict.code == "type_both"
    conservative = Settings(trace="exact", conservative_type=True)
    verdict = check(
        "response_deadline",
        {"date": "May 4, 2027", "deadline_type": "postmarked_by"},
        _page(bare),
        conservative,
    )
    assert verdict.accepted
    assert verdict.prediction["deadline_type"] == "received_by"


class Asked:
    """A fallback that answers fixed values and counts its calls."""

    def __init__(self, role: str | None, kind: DeadlineType | None) -> None:
        self.answer_role, self.answer_type, self.calls = role, kind, 0

    def role(self, page: PageInput, tagged: Tagged, roles: Sequence[str]) -> str | None:
        del page, tagged, roles
        self.calls += 1
        return self.answer_role

    def deadline_type(self, page: PageInput, tagged: Tagged) -> DeadlineType | None:
        del page, tagged
        self.calls += 1
        return self.answer_type


def test_the_fallback_is_asked_only_where_the_cues_are_silent() -> None:
    p = _page(("Something on May 4, 2027",))
    prediction = {"date": "May 4, 2027", "deadline_type": "received_by"}
    plain = check("response_deadline", prediction, p, Settings(trace="exact"))
    assert plain.code == "unknown_role"
    fallback = Asked("response_deadline", "received_by")
    asked = check("response_deadline", prediction, p, Settings(trace="exact", fallback=fallback))
    assert asked.accepted
    assert fallback.calls == 2
    quiet = Asked(None, None)
    labelled = _page(PAGE_1)
    assert check(
        "response_deadline", prediction, labelled, Settings("exact", fallback=quiet)
    ).accepted
    assert quiet.calls == 0


def test_documents_and_ssn_are_traced_only() -> None:
    p = _page(("Send these: Pay stubs for the last 30 days", "SSN 945-02-2086", "nation and"))
    exact = Settings(trace="exact")
    assert check("requested_documents", ["Pay stubs for the last 30 days."], p, exact).accepted
    assert check("requested_documents", ["Pay stub for the last 30 days"], p, exact).accepted
    assert not check("requested_documents", ["N/A"], p, exact).accepted  # whole words only
    assert not check("requested_documents", ["A signed lease"], p, exact).accepted
    assert not check("requested_documents", [], p, exact).accepted
    assert check("ssn", "945-02-2086", p, exact).accepted
    assert not check("ssn", "945-02-2087", p, exact).accepted


def _letter(
    lines: Sequence[Sequence[str]], values: Sequence[dict[str, str]], **kw: Any
) -> tuple[LetterQuestion, list[PageInput]]:
    """A two-page letter asking for the response deadline (printed on page 1)."""
    items = [item(page_no=n) for n in range(len(lines))]
    letter = Letter(
        "s9-000001/clean/all",
        "s9-000001",
        "test_v2",
        "clean",
        "layout_a_letter",
        "all_pages",
        "all",
        tuple(items),
    )
    qs = []
    for n, it in enumerate(items):
        answerable = n == 0
        qs.append(
            question(
                it,
                "response_deadline",
                "deadline",
                RESPONSE,
                answerable=answerable,
                withheld=RESPONSE,
                withheld_pages=(0,),
                qid=f"q_00000000000{n}",
            )
        )
    lq = LetterQuestion(
        question_id="l_000000000000",
        letter=letter,
        type="response_deadline",
        kind="deadline",
        params={},
        per_page=tuple(qs),
        answerable=True,
        reason=None,
        answer=RESPONSE,
        withheld_answer=None,
        withheld_pages=(),
        distractors=("July 13, 2027",),
    )
    pages = [
        page_input(
            n,
            it,
            q,
            extraction(it.item_id, v, deadline_type=kw.get("dtype", "received_by")),
            page(*ls),
        )
        for n, (it, q, v, ls) in enumerate(zip(items, qs, values, lines, strict=True))
    ]
    return lq, pages


class ScriptedRetry:
    def __init__(self, answer: Any) -> None:
        self.answer, self.calls = answer, []

    def __call__(self, page: PageInput, fb: Feedback) -> RetryOutcome:
        self.calls.append((page.position, fb))
        return RetryOutcome(self.answer, 0.9, False, 3.0)


def test_a_hearing_date_given_as_the_response_deadline_is_rejected_and_retried_once() -> None:
    lq, pages = _letter(
        [PAGE_1, PAGE_2],
        [{"response_deadline": "May 4, 2027"}, {"response_deadline": "July 13, 2027"}],
    )
    retry = ScriptedRetry(None)  # the retry says NOT_ON_PAGE
    record = answer_question(lq, pages, Settings(trace="exact"), HINTS, retry)
    assert record.status == "answered"
    assert record.prediction["date"] == "May 4, 2027"
    assert [p for p, _ in retry.calls] == [1]
    fb = retry.calls[0][1]
    assert (fb.code, fb.role, fb.field) == (
        "wrong_role",
        "hearing_request_deadline",
        "response_deadline",
    )
    rejected = record.candidates[1]
    assert not rejected.accepted
    assert rejected.retry is not None
    assert not rejected.retry.accepted
    assert record.source is not None
    assert record.source.page == 0
    assert record.source.cue is not None  # the label words that decided it


def test_a_retry_that_fixes_the_answer_is_accepted() -> None:
    lq, pages = _letter([PAGE_1], [{"response_deadline": "June 30, 2027"}])
    retry = ScriptedRetry({"date": "May 4, 2027", "deadline_type": "received_by"})
    record = answer_question(lq, pages, Settings(trace="exact"), HINTS, retry)
    assert record.status == "answered"
    assert record.confidence == 0.9
    assert record.candidates[0].retry is not None
    assert record.candidates[0].retry.accepted


def test_without_retry_or_retry_function_a_rejection_is_unverified() -> None:
    lq, pages = _letter([PAGE_1], [{"response_deadline": "June 30, 2027"}])
    retry = ScriptedRetry(RESPONSE)
    record = answer_question(lq, pages, Settings(trace="exact", retry=False), HINTS, retry)
    assert record.status == "unverified"
    assert not retry.calls
    assert answer_question(lq, pages, Settings(trace="exact"), HINTS, None).status == "unverified"


def test_two_verified_values_that_disagree_are_a_conflict() -> None:
    lines = [PAGE_1, ("Page 2 of 2", "Respond by June 30, 2027. We must receive it.")]
    lq, pages = _letter(
        lines, [{"response_deadline": "May 4, 2027"}, {"response_deadline": "June 30, 2027"}]
    )
    record = answer_question(lq, pages, Settings(trace="exact"), HINTS)
    assert record.status == "conflict"
    assert record.prediction is None


def test_not_on_the_pages_provided_with_a_hint() -> None:
    lq, pages = _letter([PAGE_2], [{"response_deadline": "July 13, 2027"}])
    record = answer_question(lq, pages, Settings(trace="exact"), HINTS, ScriptedRetry(None))
    assert record.status == "not_on_pages"
    assert record.hint_page == 0
    unreadable = [p for p in PAGE_2 if "Page" not in p]
    lq, pages = _letter([unreadable], [{"response_deadline": "July 13, 2027"}])
    assert answer_question(lq, pages, Settings(trace="exact"), HINTS).hint_page == 0


def test_tau_applies_last() -> None:
    lq, pages = _letter([PAGE_1], [{"response_deadline": "May 4, 2027"}])
    record = answer_question(lq, pages, Settings(trace="exact", tau=0.99), HINTS)
    assert record.status == "low_confidence"
    assert record.prediction is None
    assert record.confidence == 0.95


def test_the_hint_rules() -> None:
    assert choose_hint(HINTS, "response_deadline", [(2, 2)]) == 0
    assert choose_hint(HINTS, "response_deadline", [None]) == 0
    assert choose_hint(HINTS, "response_deadline", [(1, 2), (2, 3)]) == 0  # disagree on n
    assert choose_hint(HINTS, "response_deadline", [(1, 3)]) == 1  # unseen count: next page
    assert choose_hint(HINTS, "ssn", [(2, 2)]) == 0  # its page given: the first not given
    assert choose_hint(HINTS, "response_deadline", [(1, 1)]) is None
    assert choose_hint(HINTS, "office_phone_unknown_type", [(1, 2)]) == 0
