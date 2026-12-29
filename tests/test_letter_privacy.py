"""Letter content never reaches logs or error reports (README Step 7, the letter rule).

Each test sends a letter's content, or a request that carries it, through code that handles
letter content, on success and on failure. It fails if any of that content shows up:

- in a log record of any logger, at any level, with its traceback;
- in a warning, or on stdout or stderr (file-descriptor level, so subprocesses too);
- in a raised exception rendered with its whole chain, which is what an error report holds;
- in an error reply that crosses a process boundary.

Canaries are made at run time, so a traceback that quotes this file's source can never
contain one. The landing page's request bodies have the same test in
``web/landing/tests/unit/privacy.test.ts``.
"""

from __future__ import annotations

import base64
import io
import json
import logging
import secrets
import string
import tomllib
import traceback
import warnings
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from noticewise.cli import app
from noticewise.data.dataset.schema import Item
from noticewise.evals.answering import answer
from noticewise.evals.cache import JsonCache
from noticewise.evals.run import load_eval_set
from noticewise.log import LOGGER_NAME
from noticewise.speech import voxtral_worker as vw
from noticewise.speech.numbers import cardinal
from noticewise.speech.verbalize import say_date, say_id, say_money, say_phone, say_ssn
from noticewise.vision.fake import FakeGenerator
from noticewise.vision.ocr_llm import OcrLlmExtractor
from noticewise.vision.pipeline import Extractor, OcrLlmSettings, VlmSettings
from noticewise.vision.runtime import GenOutput, ModelSpec
from noticewise.vision.vlm import VlmExtractor
from tests.conftest import REPO_ROOT
from tests.fixtures.evals import EvalWorkspace

TEXT_SPEC = ModelSpec(key="text", repo="fake/text", revision="0", kind="text")
VISION_SPEC = ModelSpec(key="vision", repo="fake/vision", revision="0", kind="vision")
MIN_CANARY_CHARS = 8  # shorter printed values ("2", "$40") occur by chance in any output


def token(n: int = 12) -> str:
    """A run-time canary: lowercase letters, so no code, path or number can match it."""
    return "".join(secrets.choice(string.ascii_lowercase) for _ in range(n))


def digit_string(n: int) -> str:
    return "".join(secrets.choice(string.digits[1:]) for _ in range(n))


def report(exc: BaseException) -> str:
    """What an error report would hold: the exception, its chain and its traceback."""
    return "".join(traceback.format_exception(exc))


def assert_clean(text: str, canaries: list[str]) -> None:
    leaked = [c for c in canaries if c in text]
    assert not leaked, f"letter content reached a log or error report: {leaked}"


@dataclass
class Seen:
    """Everything the code under test wrote anywhere a log or error report would see it."""

    capfd: pytest.CaptureFixture[str]
    records: list[str] = field(default_factory=list)
    warned: list[warnings.WarningMessage] = field(default_factory=list)

    def text(self) -> str:
        out, err = self.capfd.readouterr()
        return "\n".join([*self.records, *(str(w.message) for w in self.warned), out, err])


class _Keep(logging.Handler):
    def __init__(self, into: list[str]) -> None:
        super().__init__(logging.DEBUG)
        self.into = into
        self.setFormatter(logging.Formatter("%(name)s %(levelname)s %(message)s"))

    def emit(self, record: logging.LogRecord) -> None:
        self.into.append(self.format(record))


@pytest.fixture
def seen(capfd: pytest.CaptureFixture[str]) -> Iterator[Seen]:
    """Records every logger at DEBUG (the ``noticewise`` logger does not propagate, so it
    gets its own handler), every warning, and stdout and stderr."""
    out = Seen(capfd)
    loggers = [logging.getLogger(), logging.getLogger(LOGGER_NAME)]
    levels = [lg.level for lg in loggers]
    handler = _Keep(out.records)
    for lg in loggers:
        lg.addHandler(handler)
        lg.setLevel(logging.DEBUG)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        out.warned = caught
        try:
            yield out
        finally:
            for lg, level in zip(loggers, levels, strict=True):
                lg.removeHandler(handler)
                lg.setLevel(level)


# --------------------------------------------------------------------------- reading a page


def _clean_page(ws: EvalWorkspace) -> Item:
    return next(
        i for i in ws.items.values() if i.source == "clean" and i.split == "val" and i.page == 0
    )


def _extractors(tmp_path: Path) -> list[tuple[Extractor, ModelSpec]]:
    ocr_llm = OcrLlmExtractor(
        OcrLlmSettings(model="text"),
        TEXT_SPEC,
        root=REPO_ROOT,
        ocr_cache=JsonCache(tmp_path / "ocr"),
        max_tokens=900,
    )
    vlm = VlmExtractor(
        VlmSettings(model="vision", image_tokens=400),
        VISION_SPEC,
        root=REPO_ROOT,
        resized_dir=tmp_path / "resized",
        max_tokens=900,
    )
    return [(ocr_llm, TEXT_SPEC), (vlm, VISION_SPEC)]


def test_reading_a_letter_logs_nothing_of_it(
    eval_ws: EvalWorkspace, tmp_path: Path, seen: Seen
) -> None:
    item = _clean_page(eval_ws)
    printed = sorted({f.text for f in item.fields if len(f.text) >= MIN_CANARY_CHARS})
    assert len(printed) >= 3, "the page should print a case number, a phone and dates"
    questions = load_eval_set(eval_ws.cfg, "val", REPO_ROOT).questions[item.item_id]
    page_text: list[str] = []
    for extractor, spec in _extractors(tmp_path):
        prepared = extractor.prepare(item, item.image)
        if isinstance(extractor, OcrLlmExtractor):
            # The OCR lines are the page's own words; keep the long ones as canaries too.
            lines = prepared.request.user.splitlines()[1:]
            page_text = [x.split(") ", 1)[-1] for x in lines if len(x) > 60][:5]
        fake = FakeGenerator(eval_ws.items, eval_ws.notices, corrupt=0.5, spec=spec)
        extraction = extractor.parse(item, prepared, fake.generate(prepared.request), "k")
        assert extraction.schema_valid
        for q in questions:
            answer(q, extraction)
        # A model output cut off in the middle of a value: the parse failure path.
        cut = f'{{"case_number": {{"value": "{printed[0]} {printed[-1]}'
        broken = GenOutput(cut, (cut,), (0.5,), 10, 5, 1.0, None, "length")
        assert not extractor.parse(item, prepared, broken, "k").schema_valid
    assert page_text, "the OCR text of the page should have long lines"
    assert_clean(seen.text(), printed + page_text)


# --------------------------------------------------------------------- saying an answer aloud


def _bad_value(name: str) -> tuple[Callable[[], object], str]:
    """A call with a bad letter value, and the value its error must not repeat."""
    phone, ssn, big = digit_string(7), digit_string(5), digit_string(14)
    if name == "a short phone number":
        return (lambda: say_phone(phone, "en")), phone
    if name == "a short SSN":
        short = f"{ssn[:3]}-{ssn[3:]}"
        return (lambda: say_ssn(short, "es")), short
    if name == "an id with no letters or digits":
        marks = "".join(secrets.choice("§¶†‡※") for _ in range(10))
        return (lambda: say_id(marks, "en")), marks
    if name == "a date that is not a date":
        when = f"{token()}-2026"
        return (lambda: say_date(when, "en")), when
    if name == "an amount too large to say":
        return (lambda: say_money(Decimal(f"{big}.25"), "en")), big
    return (lambda: cardinal(int(big), "es")), big


@pytest.mark.parametrize(
    ("name", "says"),
    [
        ("a short phone number", "not a 10-digit phone number"),
        ("a short SSN", "an SSN has 9 digits"),
        ("an id with no letters or digits", "no letters or digits"),
        ("a date that is not a date", "not an ISO date"),
        ("an amount too large to say", "cannot say a number outside"),
        ("a number too large to say", "cannot say a number outside"),
    ],
)
def test_a_value_that_cannot_be_spoken_is_not_quoted(name: str, says: str, seen: Seen) -> None:
    call, value = _bad_value(name)
    with pytest.raises(ValueError, match=says) as info:
        call()
    assert_clean(report(info.value), [value])
    assert_clean(seen.text(), [value])


# ------------------------------------------------------------------ the speech worker boundary


def _audio_b64() -> str:
    pcm = (np.zeros(1600, dtype=np.int16)).tobytes()
    return base64.b64encode(pcm).decode()


def test_the_speech_worker_never_echoes_a_request(seen: Seen) -> None:
    facts, op, tokens, instruction = token(), token(), token(), token()
    good: dict[str, Any] = {
        "op": "answer",
        "audio": {"rate": 16000, "pcm16": _audio_b64()},
        "facts": facts,
        "instruction": instruction,
        "lang": "en",
        "max_tokens": 64,
    }
    lines = [
        f'{{"id": 1, "op": "answer", "facts": "{facts}"',  # cut off: not JSON
        json.dumps({"id": 2, "op": op, "facts": facts}),
        json.dumps({**good, "id": 3, "max_tokens": tokens}),
        json.dumps({**good, "id": 4, "audio": {"rate": facts, "pcm16": _audio_b64()}}),
        json.dumps({**good, "id": 5, "instruction": "__error__"}),
        json.dumps({key: v for key, v in {**good, "id": 6}.items() if key != "lang"}),
        json.dumps({"op": "shutdown"}),
    ]
    out = io.StringIO()
    assert vw.serve(vw.FakeHandler(), io.StringIO("\n".join(lines) + "\n"), out) == 0
    replies = [json.loads(x) for x in out.getvalue().splitlines()[1:]]
    assert len(replies) == len(lines) - 1
    assert not any(r["ok"] for r in replies), "every request above is refused"
    assert_clean(out.getvalue(), [facts, op, tokens, instruction])
    assert_clean(seen.text(), [facts, op, tokens, instruction])


# -------------------------------------------------------------------------- crash reports


def test_the_cli_crash_report_never_shows_local_variables() -> None:
    # Typer's rich traceback can print every frame's local variables: a letter's text, its
    # image bytes. It is off by default in this Typer version; the app says so explicitly.
    assert app.pretty_exceptions_show_locals is False


# Error trackers and analytics that receive what the code sends them. Adding one needs a
# scrubber and a canary test that runs a letter through it; then list it in ALLOWED_SDKS with
# that test's name.
TRACKER_SDKS = frozenset(
    {
        "airbrake",
        "amplitude-analytics",
        "analytics-python",
        "bugsnag",
        "datadog",
        "ddtrace",
        "honeybadger",
        "langfuse",
        "langsmith",
        "logfire",
        "mixpanel",
        "newrelic",
        "posthog",
        "raygun4py",
        "rollbar",
        "segment-analytics-python",
        "sentry-sdk",
    }
)
ALLOWED_SDKS: dict[str, str] = {}


def _locked_packages() -> set[str]:
    lock = tomllib.loads((REPO_ROOT / "uv.lock").read_text(encoding="utf-8"))
    return {str(p["name"]).lower() for p in lock.get("package", [])}


def test_no_error_tracker_or_analytics_sdk_is_installed() -> None:
    found = (_locked_packages() & TRACKER_SDKS) - set(ALLOWED_SDKS)
    assert not found, (
        f"{sorted(found)} would receive whatever the code sends: letter content must never "
        "reach one (README Step 7). Add it only with a scrubber and a canary-letter test."
    )
    assert "sentry-sdk" in TRACKER_SDKS  # the list itself is not empty by accident
