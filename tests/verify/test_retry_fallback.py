"""The corrective retry (prompt, schema, parsing, cache) and the text-model fallback."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from noticewise.evals.cache import JsonCache
from noticewise.evals.run import ModelPool
from noticewise.verify.config import load_verify_config
from noticewise.verify.cues import tag_page
from noticewise.verify.fallback import TextFallback
from noticewise.verify.retry import (
    Retrier,
    feedback_text,
    parse_retry,
    retry_request,
    retry_schema,
)
from noticewise.verify.verifier import Feedback, PageInput
from noticewise.vision.pipeline import Prepared
from noticewise.vision.runtime import GenOutput, GenRequest, ModelSpec
from tests.conftest import REPO_ROOT
from tests.verify.helpers import extraction, identity, item, page

SPEC = ModelSpec(key="fake", repo="fake/model", revision="0", kind="text")


def _out(data: Any) -> GenOutput:
    text = data if isinstance(data, str) else json.dumps(data)
    chunks = tuple(text[i : i + 3] for i in range(0, len(text), 3))
    return GenOutput(text, chunks, tuple(0.9 for _ in chunks), 5, len(chunks), 1.5, None, "stop")


@pytest.mark.parametrize(
    ("fb", "expected"),
    [
        (
            Feedback(
                "wrong_role",
                "response_deadline",
                "07/14/2026",
                "date",
                "hearing_request_deadline",
                "request by",
            ),
            "The date you gave, 07/14/2026, is printed after 'request by'; that is the hearing "
            "request deadline. Give the response deadline as printed on this page, or NOT_ON_PAGE.",
        ),
        (Feedback("unknown_role", "case_number", "X-1", "id"), "nothing next to it says"),
        (
            Feedback("not_printed", "premium", "$5.00", "money"),
            "The amount you gave, $5.00, is not printed",
        ),
        (Feedback("unreadable", "office_phone", "555", "phone"), "is not a phone number"),
        (
            Feedback(
                "type_mismatch", "response_deadline", "May 4", "date", found_type="received_by"
            ),
            "must be received by that date",
        ),
        (
            Feedback("type_both", "response_deadline", "May 4", "date"),
            "both receiving and postmarking",
        ),
        (Feedback("type_no_cue", "response_deadline", "May 4", "date"), "Nothing next to May 4"),
    ],
)
def test_feedback_says_what_was_given_where_and_why(fb: Feedback, expected: str) -> None:
    assert expected in feedback_text(fb)


def test_the_retry_schema_is_narrowed_to_one_field() -> None:
    schema = retry_schema("response_deadline", "lines")
    assert list(schema["properties"]) == ["response_deadline", "deadline_type"]
    assert list(retry_schema("premium", "bbox_2d")["properties"]) == ["premium"]
    item_props = retry_schema("premium", "bbox_2d")["properties"]["premium"]["properties"]
    assert item_props["bbox_2d"]["items"]["maximum"] == 1000


def _prepared(pipeline: str) -> Prepared:
    request = GenRequest(
        system="s",
        user="[0] OCR line",
        schema={},
        max_tokens=10,
        image=Path("img.png") if pipeline == "vlm" else None,
    )
    return Prepared(request, {"pipeline": pipeline, "image_sha256": "0" * 64}, None)


def test_retry_requests_keep_the_step3_key_and_add_the_prompt() -> None:
    fb = Feedback("not_printed", "premium", "$5.00", "money")
    a, parts = retry_request("ocr_llm", _prepared("ocr_llm"), fb, 64, "x")
    assert a.user.startswith("[0] OCR line")  # the page's OCR lines, then the feedback
    assert "$5.00" in a.user
    assert a.image is None
    assert parts["image_sha256"] == "0" * 64
    assert parts["retry"] == 1
    b, other = retry_request("vlm", _prepared("vlm"), fb, 64, "x")
    assert b.image == Path("img.png")
    assert other["prompt_sha256"] != parts["prompt_sha256"]
    fb2 = Feedback("not_printed", "premium", "$6.00", "money")
    assert retry_request("ocr_llm", _prepared("ocr_llm"), fb2, 64, "x")[1] != parts


def test_parse_retry() -> None:
    assert parse_retry(_out({"premium": {"value": "$5.00", "lines": [3]}}), "premium")[0] == "$5.00"
    assert parse_retry(_out({"premium": {"value": "NOT_ON_PAGE", "lines": []}}), "premium") == (
        None,
        None,
    )
    assert parse_retry(_out('{"premium": {"value": "$5.'), "premium") == (None, None)
    assert parse_retry(_out([1, 2]), "premium") == (None, None)
    value, conf = parse_retry(
        _out(
            {
                "response_deadline": {"value": "May 4, 2027", "lines": []},
                "deadline_type": "received_by",
            }
        ),
        "response_deadline",
    )
    assert value == {"date": "May 4, 2027", "deadline_type": "received_by"}
    assert conf == 0.9
    value, _ = parse_retry(
        _out(
            {
                "response_deadline": {"value": "May 4, 2027", "lines": []},
                "deadline_type": "not_stated",
            }
        ),
        "response_deadline",
    )
    assert value["deadline_type"] is None


class Canned:
    def __init__(self, spec: ModelSpec, answer: Any) -> None:
        self.spec, self.answer, self.requests = spec, answer, []  # type: list[GenRequest]

    def generate(self, request: GenRequest) -> GenOutput:
        self.requests.append(request)
        return _out(self.answer)


def _page_input(lines: tuple[str, ...]) -> PageInput:
    cfg = load_verify_config(root=REPO_ROOT)
    it = item()
    return PageInput(
        0, it, None, extraction(it.item_id), tag_page(page(*lines), cfg.cues, cfg.context), identity
    )


def test_the_retrier_calls_once_then_serves_the_cache(tmp_path: Path) -> None:
    made: list[Canned] = []

    def factory(spec: ModelSpec) -> Canned:
        made.append(Canned(spec, {"premium": {"value": "$5.00", "lines": []}}))
        return made[-1]

    pool = ModelPool(factory)  # type: ignore[arg-type]
    retrier = Retrier(
        "ocr_llm", {"clean-s9-000001-p0": _prepared("ocr_llm")}, pool, JsonCache(tmp_path), 64, SPEC
    )
    fb = Feedback("not_printed", "premium", "$6.00", "money")
    p = _page_input(("Your monthly premium $5.00",))
    first = retrier(p, fb)
    second = retrier(p, fb)
    assert (first.prediction, first.cache_hit, second.cache_hit) == ("$5.00", False, True)
    assert (retrier.calls, retrier.hits) == (1, 1)
    assert retrier.seconds == 1.5
    assert len(made[0].requests) == 1


def test_the_fallback_classifies_and_caches(tmp_path: Path) -> None:
    cfg = load_verify_config(root=REPO_ROOT)
    answers = iter(
        [
            {"role": "response_deadline"},
            {"role": "other"},
            {"deadline_type": "postmarked_by"},
            {"deadline_type": "not_stated"},
            "{bad",
        ]
    )

    class Seq:
        spec = SPEC

        def generate(self, request: GenRequest) -> GenOutput:
            del request
            return _out(next(answers))

    pool = ModelPool(lambda _spec: Seq())  # type: ignore[arg-type,return-value]
    fb = TextFallback(pool, JsonCache(tmp_path), SPEC, cfg.cues)
    p = _page_input(("Something on May 4, 2027",))
    tagged = p.roles.tagged[0]
    assert fb.role(p, tagged, ["response_deadline"]) == "response_deadline"
    assert fb.role(p, tagged, ["response_deadline"]) == "response_deadline"  # cached
    assert (fb.calls, fb.hits) == (1, 1)
    other = _page_input(("Something else on June 4, 2027",))
    assert fb.role(other, other.roles.tagged[0], ["response_deadline"]) is None
    assert fb.deadline_type(p, tagged) == "postmarked_by"
    assert fb.deadline_type(other, other.roles.tagged[0]) is None
    third = _page_input(("A third page, May 9, 2027",))
    assert fb.deadline_type(third, third.roles.tagged[0]) is None  # not JSON
