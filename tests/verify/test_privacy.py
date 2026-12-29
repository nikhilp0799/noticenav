"""The letter rule for ``verify/``: a canary letter runs through the verifier (accepted,
rejected and retried, abstained, conflict, not on the pages), the retry and the fallback,
with every logger at DEBUG. No canary may appear in logs, warnings, stdout, stderr or any
raised exception's report. Same check as tests/test_letter_privacy.py."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from noticewise.eval_cli import cache_only_factory
from noticewise.evals.cache import JsonCache
from noticewise.evals.run import EvalError, ModelPool
from noticewise.verify.config import load_verify_config
from noticewise.verify.fallback import TextFallback
from noticewise.verify.hints import HintTable
from noticewise.verify.letters import Letter, LetterQuestion
from noticewise.verify.metrics import baseline_row, verified_row
from noticewise.verify.retry import Retrier
from noticewise.verify.verifier import Feedback, Settings, answer_question
from noticewise.vision.pipeline import Prepared
from noticewise.vision.runtime import GenOutput, GenRequest, ModelSpec
from tests.conftest import REPO_ROOT
from tests.test_letter_privacy import Seen, assert_clean, digit_string, report, token
from tests.test_letter_privacy import seen as seen
from tests.verify.helpers import extraction, item, page, page_input, question

SPEC = ModelSpec(key="text", repo="fake/text", revision="0", kind="text")


class Echo:
    """A model that answers with letter content (the canaries) in its output."""

    def __init__(self, spec: ModelSpec, words: list[str]) -> None:
        self.spec, self.words = spec, words

    def generate(self, request: GenRequest) -> GenOutput:
        props = request.schema["properties"]
        key = next(iter(props))
        if key in ("role", "deadline_type") and len(props) == 1:
            data = {key: props[key]["enum"][0]}
        else:
            data = {key: {"value": " ".join(self.words), "lines": []}}
        text = json.dumps(data)
        return GenOutput(text, (text,), (0.9,), 1, 1, 0.1, None, "stop")


def test_a_canary_letter_leaves_no_trace(seen: Seen, tmp_path: Path) -> None:
    words = [token() for _ in range(4)]
    upper = token().upper()
    case = f"ZQ{upper}-{digit_string(6)}"
    canaries = [*words, upper, case]
    p1 = (
        f"{words[0]} Page 1 of 2 Case number {case}",
        f"Respond by May 4, 2027. We must receive {words[1]} by then.",
        f"Send {words[2]} {words[3]} statements for the last 30 days",
        "Ask for a fair hearing by May 30, 2027",
    )
    p2 = (f"{words[0]} Page 2 of 2", "Respond by June 9, 2027. We must receive it.")
    items = [item(page_no=0), item(page_no=1)]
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
    cfg = load_verify_config(root=REPO_ROOT)
    prepared = {
        it.item_id: Prepared(GenRequest("s", " ".join(words), {}, 10), {"k": it.item_id}, None)
        for it in items
    }
    pool = ModelPool(lambda spec: Echo(spec, canaries))  # type: ignore[arg-type,return-value]
    retrier = Retrier("ocr_llm", prepared, pool, JsonCache(tmp_path / "c"), 32, SPEC)
    fallback = TextFallback(pool, JsonCache(tmp_path / "f"), SPEC, cfg.cues)
    hints = HintTable({}, {})
    cases = [
        ("case_number", "id", case, [{"case_number": case}, {}]),  # accepted
        (
            "response_deadline",
            "deadline",
            {"date": "2027-05-04", "deadline_type": "received_by"},
            [{"response_deadline": "May 4, 2027"}, {"response_deadline": "June 9, 2027"}],
        ),  # conflict
        (
            "hearing_request_deadline",
            "date",
            "2027-05-30",
            [{"hearing_request_deadline": "May 4, 2027"}, {}],
        ),  # rejected, retried, unverified
        ("premium", "money", "5.00", [{"premium": f"${digit_string(3)}.00"}, {}]),  # not on pages
        ("requested_documents", "documents", [" ".join(words)], [{}, {}]),
    ]
    for settings in (Settings("exact"), Settings("fuzzy", fallback=fallback)):
        for qtype, kind, answer, values in cases:
            qs = [
                question(it, qtype, kind, answer, qid=f"q_00000000000{n}")
                for n, it in enumerate(items)
            ]
            docs = [(f"{w} papers", None) for w in words] if qtype == "requested_documents" else ()
            pages = [
                page_input(
                    n,
                    it,
                    q,
                    extraction(it.item_id, v, deadline_type="received_by", documents=docs),
                    page(*ls),
                )
                for n, (it, q, v, ls) in enumerate(zip(items, qs, values, (p1, p2), strict=True))
            ]
            lq = LetterQuestion(
                "l_000000000001",
                letter,
                qtype,
                kind,
                {},
                tuple(qs),
                True,
                None,
                answer,
                None,
                (),
                tuple(canaries),
            )
            record = answer_question(lq, pages, settings, hints, retrier)
            verified_row(lq, record, "v2_seen")
            baseline_row(lq, {p.item.item_id: p.extraction for p in pages}, 0.5, "v2_seen")
    assert retrier.calls > 0
    refusing = Retrier(
        "ocr_llm", prepared, ModelPool(cache_only_factory), JsonCache(tmp_path / "x"), 32, SPEC
    )
    feedback = Feedback("not_printed", "premium", case, "money")
    with pytest.raises(EvalError) as caught:  # a cache miss with no model: the report is clean
        refusing(pages[0], feedback)
    assert_clean(report(caught.value), canaries)
    assert_clean(seen.text(), canaries)
