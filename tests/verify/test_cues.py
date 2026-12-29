"""Role tagging from the printed words around a value (decision 2), on OCR lines built here
with the train layouts' wording."""

from __future__ import annotations

import pytest

from noticewise.verify.config import load_verify_config
from noticewise.verify.cues import (
    UNKNOWN,
    find_ssns,
    find_values,
    nearest_cue,
    printed_page,
    simplify,
    tag_page,
    truth_roles,
    types_in,
)
from tests.conftest import REPO_ROOT
from tests.verify.helpers import line, page, repo_cues, roles_of, tagged


def test_values_are_found_with_the_2c_normalisers() -> None:
    found = find_values(
        line(
            0,
            "Notice date Dec. 4, 2026 due 12/04/2026 pay $1,392.67 call (802) 555-0141 "
            "case WM-RN-55574117 ref REFO795931057 SSN XXX-XX-0283 Page 1 of 2",
        )
    )
    kinds = [(o.kind, o.canonical) for o in found]
    assert ("date", "2026-12-04") in kinds
    assert kinds.count(("date", "2026-12-04")) == 2  # long and numeric are one date
    assert ("money", "1392.67") in kinds
    assert ("phone", "+18025550141") in kinds
    assert ("id", "WMRN55574117") in kinds
    assert ("id", "REFO795931057") in kinds  # OCR's O for 0 is still an ID
    assert not any(o.text.startswith("XXX") for o in found)  # a masked SSN is not an ID
    assert find_ssns([line(0, "SSN 945-02-2086"), line(1, "SSN XXX-XX-0283")]) == ["945022086"]


@pytest.mark.parametrize(
    ("lines", "value", "role"),
    [
        # A
        (["Please send us these items by May 4, 2027"], "May 4, 2027", "response_deadline"),
        (
            [
                "we need a few more items. We must receive copies of the",
                "following by May 4, 2027.",
            ],
            "May 4, 2027",
            "response_deadline",
        ),
        (
            [
                "You have the right to ask for a fair hearing. We must receive your request "
                "by July 13, 2027."
            ],
            "July 13, 2027",
            "hearing_request_deadline",
        ),
        (
            ["Your coverage could end on June 30, 2027. If that happens"],
            "June 30, 2027",
            "coverage_end_date",
        ),
        (["Jacqueline Joseph Date April 14, 2027"], "April 14, 2027", "notice_date"),
        (["This letter was printed on April 12, 2027."], "April 12, 2027", "printed_date"),
        # B
        (["Mail by May 10, 2027 (postmark date)"], "May 10, 2027", "response_deadline"),
        (
            [
                "We will have to stop your coverage. Your last day of coverage",
                "would be June 30, 2027.",
            ],
            "June 30, 2027",
            "coverage_end_date",
        ),
        # C
        (
            ["Westmark Health Coverage Renewal Form Respond by 04/26/2027"],
            "04/26/2027",
            "response_deadline",
        ),
        (
            ["you can ask for a fair hearing. Ask by 07/04/2027."],
            "07/04/2027",
            "hearing_request_deadline",
        ),
        (["Date of birth 02/10/1990 Yes"], "02/10/1990", "date_of_birth"),
        # D
        (
            [
                "Your coverage ends on this date if the items above are not sent in time "
                "May 31, 2026"
            ],
            "May 31, 2026",
            "coverage_end_date",
        ),
        (
            ["Last day to ask for a fair hearing if you disagree with a decision June 1, 2026"],
            "June 1, 2026",
            "hearing_request_deadline",
        ),
        # F
        (
            ["Your first deadline is Nov. 1, 2027. Each item below has its own due date."],
            "Nov. 1, 2027",
            "response_deadline",
        ),
    ],
)
def test_dates_get_the_train_layouts_roles(lines: list[str], value: str, role: str) -> None:
    assert roles_of(page(*lines))[value] == role


def test_amounts_ids_and_phones_get_their_roles() -> None:
    roles = roles_of(
        page(
            "Monthly household income we have on file $1,405.56",
            "Income limit for your household size $3,970.00",
            "Your monthly premium $0.00",
            "Case number WM-RN-42270154",
            "Notice number: REF8608035715",
            "Westmark Department of Health Coverage Notice HC-210",
            "Questions Call (802) 555-0123 - TTY (802) 555-0196",
            "free language services are available. Call 413-555-0140",
        )
    )
    assert roles["$1,405.56"] == "monthly_income_on_file"
    assert roles["$3,970.00"] == "monthly_income_limit"  # not "household size"
    assert roles["$0.00"] == "monthly_premium"
    assert roles["WM-RN-42270154"] == "case_number"
    assert roles["REF8608035715"] == "reference_id"  # "notice number" beats "notice"
    assert roles["HC-210"] == "form_number"
    assert roles["(802) 555-0123"] == "office_phone"
    assert roles["(802) 555-0196"] == "tty_phone"  # the nearest cue, after the office phone
    assert roles["413-555-0140"] == "language_line_phone"  # the longer cue on a tie


def test_an_unlabelled_value_is_unknown() -> None:
    assert roles_of(page("Westmark Department of Health Coverage HC-210"))["HC-210"] == UNKNOWN
    assert roles_of(page("Something happened on March 3, 2026"))["March 3, 2026"] == UNKNOWN


def test_the_nearest_cue_wins() -> None:
    cues, _ = repo_cues()
    table = {"hearing_request_deadline": ("fair hearing",), "response_deadline": ("send us by",)}
    assert nearest_cue("ask for a fair hearing then send us by", table) == (
        "response_deadline",
        "send us by",
    )
    assert nearest_cue("nothing here", table) is None
    assert simplify("Mail by: (postmark)") == "mail by postmark"
    assert types_in("we must receive it", cues) == {"received_by"}
    assert types_in("envelope must be postmarked", cues) == {"postmarked_by"}
    assert types_in("we go by the date the items reach us", cues) == frozenset()


def test_a_column_of_one_date_is_the_response_deadline_and_of_several_item_deadlines() -> None:
    same = tagged(
        page(
            "# What we need from you Postmark by",
            "1 Pay stubs for the last 30 days March 19, 2026",
            "2 A signed lease or rental agreement March 19, 2026",
            "3 A utility bill dated in the last 60 days March 19, 2026",
        )
    )
    assert {t.role for t in same.tagged} == {"response_deadline"}
    assert all(t.types == {"postmarked_by"} for t in same.tagged)  # the header, past the rows
    staggered = tagged(
        page(
            "Item What to send Must arrive by",
            "1 A signed lease or rental agreement Nov. 1, 2027",
            "2 A copy of any other health insurance card Dec. 6, 2027",
            "3 A record of business income and expenses Nov. 29, 2027",
        )
    )
    assert {t.role for t in staggered.tagged} == {"item_deadline"}
    assert staggered.page_types == {"received_by"}


def test_a_label_split_into_its_own_line_on_the_same_row_counts() -> None:
    label = line(0, "* A record of business income Your monthly premium", row=0)
    value = line(1, "$0.00", row=0, x=600)
    assert {t.occurrence.text: t.role for t in tagged([label, value]).tagged}["$0.00"] == (
        "monthly_premium"
    )


def test_the_deadline_type_comes_from_the_deadline_s_own_words_not_the_hearing_s() -> None:
    roles = tagged(
        page(
            "Mail us these items postmarked by May 4, 2027",
            "If you think we made a mistake",
            "You have the right to ask for a fair hearing. We must receive your request by "
            "July 13, 2027.",
        )
    )
    deadline = next(t for t in roles.tagged if t.role == "response_deadline")
    assert deadline.types == {"postmarked_by"}
    assert roles.page_types == {"postmarked_by"}  # the hearing's "receive" is not counted


def test_printed_page_numbers_are_read_with_ocr_slips() -> None:
    assert printed_page([line(0, "Form ID REF3737817936 Page lof 2")]) == (1, 2)
    assert printed_page([line(0, "Case WM-RN-90957009 : Page 2 of 2")]) == (2, 2)
    assert printed_page([line(0, "no number here")]) is None
    assert printed_page([line(0, "Page 1 of 2"), line(1, "Page 2 of 2")]) is None  # not unique


def test_truth_roles_map_ocr_boxes_to_ground_truth_fields() -> None:
    cfg = load_verify_config(root=REPO_ROOT)
    lines = page("Respond by May 4, 2027")
    occ = find_values(lines[0])[0]
    role_of = truth_roles([("response_deadline", occ.box), ("case_number", occ.box)], lambda b: b)
    assert role_of(occ) == "response_deadline"  # only fields of the value's kind
    far = truth_roles([("response_deadline", (900.0, 900.0, 950.0, 950.0))], lambda b: b)
    assert far(occ) is None
    override = tag_page(lines, cfg.cues, cfg.context, roles_override=role_of)
    assert override.tagged[0].cue is None
