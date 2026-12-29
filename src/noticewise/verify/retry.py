"""The corrective retry (plan section 3, decision 3).

One call per rejected (page, field) per letter, with the same model and frozen settings as
the extraction: pipeline A gets the page's OCR lines, B the image at its frozen token
budget. The retry has its own prompt and a narrowed schema (the one field, plus the
deadline type for a response deadline). The feedback says what was given, where it was
found and why it was rejected.

Retries are cached in the shared model-output cache. The key is the Step 3 extraction's
key plus the retry prompt's and schema's hashes, so a rerun costs no model call and the
same (page, field, rejected value) is retried once across the letters that share a page.

The feedback quotes letter content. It goes to the local model and nowhere else: it is
never logged or raised (the letter rule).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Final, Literal

from noticewise.evals.cache import JsonCache
from noticewise.evals.run import ModelPool
from noticewise.verify.verifier import Feedback, PageInput, RetryOutcome
from noticewise.vision.jsonspan import JsonSpanError, Span, parse
from noticewise.vision.pipeline import Prepared, canonical_sha256
from noticewise.vision.prompts import VLM_SYSTEM, sha256
from noticewise.vision.runtime import GenOutput, GenRequest
from noticewise.vision.schema import (
    BOX_SCALE,
    DEADLINE_TYPES,
    ILLEGIBLE,
    MAX_LINE_ID,
    MAX_LINE_REFS,
    MAX_VALUE_CHARS,
    NOT_ON_PAGE,
    TokenTrace,
    span_confidence,
    state_of,
)

RETRY_VERSION: Final = 1
BoxKey = Literal["lines", "bbox_2d"]

FIELD_TEXT: Final = {
    "response_deadline": (
        "response_deadline: the date by which the reader must respond or send what is asked "
        "for. Not the notice date, the printed date, the coverage end date or the hearing "
        "deadline.\ndeadline_type: received_by if the response must be received by that "
        "date, postmarked_by if it must be postmarked by then, not_stated if the page does "
        "not say."
    ),
    "hearing_request_deadline": "hearing_request_deadline: the last day to ask for a fair hearing.",
    "income_on_file": ("income_on_file: the monthly household income the agency has on file."),
    "income_limit": "income_limit: the monthly income limit for the household's size.",
    "premium": "premium: the monthly premium.",
    "case_number": "case_number: the case number (not a reference ID or a form number).",
    "office_phone": (
        "office_phone: the office's main phone number (not a TTY or language line number)."
    ),
}
FIELD_NAMES: Final = {
    "response_deadline": "the response deadline",
    "hearing_request_deadline": "the hearing request deadline",
    "income_on_file": "the monthly income on file",
    "income_limit": "the monthly income limit",
    "premium": "the monthly premium",
    "case_number": "the case number",
    "office_phone": "the office phone number",
}
ROLE_NAMES: Final = {
    "response_deadline": "the response deadline",
    "hearing_request_deadline": "the hearing request deadline",
    "coverage_end_date": "the coverage end date",
    "notice_date": "the notice date",
    "printed_date": "the date the letter was printed",
    "date_of_birth": "a date of birth",
    "item_deadline": "the due date of one requested item",
    "monthly_income_on_file": "the income on file",
    "monthly_income_limit": "the income limit",
    "monthly_premium": "the monthly premium",
    "case_number": "the case number",
    "reference_id": "a reference ID",
    "form_number": "the form number",
    "office_phone": "the office phone number",
    "tty_phone": "the TTY number",
    "language_line_phone": "the language line number",
}
KIND_NAMES: Final = {"date": "date", "money": "amount", "id": "number", "phone": "phone number"}
TYPE_WORDS: Final = {"received_by": "received", "postmarked_by": "postmarked"}
RULES: Final = (
    f"Copy the value exactly as printed on this page. Write {NOT_ON_PAGE} as the value when it "
    f"is not on this page and {ILLEGIBLE} when it is printed but you cannot read it. Never "
    "guess, infer or compute a value."
)
TEXT_SYSTEM: Final = (
    "You read the OCR text of one page of a letter and report one value printed on it as "
    "JSON. Each line starts with its id in brackets; lines lists the ids of the lines the "
    "value came from."
)
VLM_USER: Final = (
    "Report one value from this page as JSON. bbox_2d is the box of the value as "
    f"[x1, y1, x2, y2] on a 0-{BOX_SCALE} scale."
)


def feedback_text(fb: Feedback) -> str:
    """The corrective message for one rejection (letter content: the model only)."""
    want = FIELD_NAMES[fb.field]
    kind = KIND_NAMES.get(fb.kind or "", "value")
    again = f"Give {want} as printed on this page, or {NOT_ON_PAGE}."
    if fb.code == "wrong_role" and fb.role is not None:
        where = f" after '{fb.cue}'" if fb.cue else ""
        role = ROLE_NAMES.get(fb.role, "another value")
        return f"The {kind} you gave, {fb.given}, is printed{where}; that is {role}. {again}"
    if fb.code == "unknown_role":
        return (
            f"The {kind} you gave, {fb.given}, is printed on this page, but nothing next to it "
            f"says that it is {want}. {again}"
        )
    if fb.code == "not_printed":
        return f"The {kind} you gave, {fb.given}, is not printed on this page. {again}"
    if fb.code == "unreadable":
        return f"Your answer, {fb.given}, is not a {kind}. {again}"
    if fb.code == "type_mismatch" and fb.found_type is not None:
        return (
            f"This page says the response must be {TYPE_WORDS[fb.found_type]} by that date. "
            "Give the response deadline and its deadline_type as this page states them."
        )
    if fb.code == "type_both":
        return (
            f"This page mentions both receiving and postmarking near {fb.given}. Give the "
            "response deadline and its deadline_type exactly as this page states them for the "
            "response."
        )
    return (
        f"Nothing next to {fb.given} says whether the response must be received or postmarked "
        "by that date. Give the response deadline and its deadline_type exactly as this page "
        f"states them, or {NOT_ON_PAGE}."
    )


def retry_schema(field_name: str, box_key: BoxKey) -> dict[str, Any]:
    if box_key == "lines":
        item: dict[str, Any] = {"type": "integer", "minimum": 0, "maximum": MAX_LINE_ID}
    else:
        item = {"type": "integer", "minimum": 0, "maximum": BOX_SCALE}
    locator = {"type": "array", "items": item, "maxItems": MAX_LINE_REFS}
    value = {"type": "string", "maxLength": MAX_VALUE_CHARS}
    props: dict[str, Any] = {
        field_name: {
            "type": "object",
            "properties": {"value": value, box_key: locator},
            "required": ["value", box_key],
            "additionalProperties": False,
        }
    }
    if field_name == "response_deadline":
        props["deadline_type"] = {"enum": list(DEADLINE_TYPES)}
    return {
        "type": "object",
        "properties": props,
        "required": list(props),
        "additionalProperties": False,
    }


def retry_request(
    pipeline: str, prepared: Prepared, fb: Feedback, max_tokens: int, item_id: str
) -> tuple[GenRequest, dict[str, Any]]:
    """The retry's request and its cache-key parts."""
    box_key: BoxKey = "lines" if pipeline == "ocr_llm" else "bbox_2d"
    schema = retry_schema(fb.field, box_key)
    guide = f"{FIELD_TEXT[fb.field]}\n{RULES}"
    message = feedback_text(fb)
    if pipeline == "ocr_llm":
        system = f"{TEXT_SYSTEM}\n{guide}"
        user = f"{prepared.request.user}\n\n{message}"
        image = None
    else:
        system = VLM_SYSTEM
        user = f"{VLM_USER}\n{guide}\n\n{message}"
        image = prepared.request.image
    request = GenRequest(
        system=system,
        user=user,
        schema=schema,
        max_tokens=max_tokens,
        image=image,
        item_id=item_id,
    )
    parts = {
        **prepared.key_parts,
        "retry": RETRY_VERSION,
        "max_tokens": max_tokens,
        "prompt_sha256": sha256(system, user),
        "schema_sha256": canonical_sha256(schema),
    }
    return request, parts


def _span(node: Any) -> Span | None:
    return node if isinstance(node, Span) else None


def parse_retry(output: GenOutput, field_name: str) -> tuple[Any, float | None]:
    """(prediction in the Step 3 answer's form, confidence); None for NOT_ON_PAGE, ILLEGIBLE
    or an output that is not the schema's JSON."""
    try:
        root = parse(output.text)
    except JsonSpanError:
        return None, None
    if not isinstance(root, dict):
        return None, None
    node = root.get(field_name)
    span = _span(node.get("value")) if isinstance(node, dict) else None
    if span is None or state_of(span.value) != "read":
        return None, None
    trace = TokenTrace(output.token_texts, output.token_probs)
    confidence = span_confidence(trace, span.start, span.end)
    value = span.value.strip()
    if field_name != "response_deadline":
        return value, confidence
    dtype = _span(root.get("deadline_type"))
    kind = dtype.value if dtype is not None and dtype.value in TYPE_WORDS else None
    type_conf = None if dtype is None else span_confidence(trace, dtype.start, dtype.end)
    known = [c for c in (confidence, type_conf) if c is not None]
    return {"date": value, "deadline_type": kind}, (min(known) if known else None)


@dataclass
class Retrier:
    """The retry function the verifier calls, for one pipeline."""

    pipeline: str
    prepared: Mapping[str, Prepared]  # by item id: the Step 3 extraction's request and key
    pool: ModelPool
    cache: JsonCache
    max_tokens: int
    spec_of: Any  # the extractor's ModelSpec
    calls: int = 0
    hits: int = 0
    seconds: float = 0.0
    keys: set[str] = field(default_factory=set)

    def __call__(self, page: PageInput, fb: Feedback) -> RetryOutcome:
        prepared = self.prepared[page.item.item_id]
        request, parts = retry_request(
            self.pipeline, prepared, fb, self.max_tokens, page.item.item_id
        )

        def generate() -> dict[str, Any]:
            return self.pool.get(self.spec_of).generate(request).to_json()

        key, record, hit = self.cache.get_or_compute(parts, generate)
        self.keys.add(key)
        output = GenOutput.from_json(record)
        if hit:
            self.hits += 1
        else:
            self.calls += 1
            self.seconds += output.latency_s
        prediction, confidence = parse_retry(output, fb.field)
        return RetryOutcome(prediction, confidence, hit, output.latency_s)
