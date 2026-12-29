"""The answer record: what the verified system answered for one letter question, and why.

A record holds letter content (values, boxes, label words, retry feedback). Under the
letter rule it is shown with the result and then dropped; this evaluation keeps records of
synthetic letters only, in its run folders. Nothing here is logged.

Check outcomes are codes, never values: ``role:hearing_request_deadline``,
``type:no_cue`` and so on.
"""

from __future__ import annotations

from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field

from noticewise.vision.schema import Box

Status = Literal["answered", "not_on_pages", "unverified", "conflict", "low_confidence"]
STATUSES: Final[tuple[Status, ...]] = (
    "answered",
    "not_on_pages",
    "unverified",
    "conflict",
    "low_confidence",
)
CheckName = Literal["value", "trace", "role", "type", "documents", "ssn"]
CHECKS: Final[tuple[CheckName, ...]] = ("value", "trace", "role", "type", "documents", "ssn")


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Check(_Frozen):
    name: CheckName
    passed: bool
    detail: str = ""  # a code: the role found, "no_cue", "both_types", ...


class Source(_Frozen):
    """Where an accepted answer is printed: the provided page, the supporting occurrence's
    box (original-image pixels), its role and the label words that decided it."""

    page: int  # position among the letter's provided pages
    item_id: str
    box: Box | None
    role: str | None
    cue: str | None


class RetryRecord(_Frozen):
    feedback_code: str  # why the first answer was rejected (no values)
    prediction: Any  # None: NOT_ON_PAGE, unreadable or invalid output
    confidence: float | None
    accepted: bool
    cache_hit: bool
    latency_s: float


class Candidate(_Frozen):
    """One provided page's answer and what the verifier made of it."""

    page: int
    item_id: str
    prediction: Any
    confidence: float | None
    checks: tuple[Check, ...]
    accepted: bool
    retry: RetryRecord | None = None


class AnswerRecord(_Frozen):
    letter_id: str
    question_id: str
    type: str
    status: Status
    prediction: Any  # None unless answered
    confidence: float | None
    source: Source | None = None
    hint_page: int | None = Field(default=None, ge=0)  # 0-based page of the letter
    candidates: tuple[Candidate, ...] = ()

    @property
    def retries(self) -> int:
        return sum(c.retry is not None for c in self.candidates)
