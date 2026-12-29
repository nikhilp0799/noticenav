"""The text-model fallback ablation (decisions 2 and 8).

Where the cue table is silent (a traced value whose role is unknown, or a response
deadline with no received-by or postmarked-by cue), a text model classifies the value's
context. It is a declared ablation, run once on test_v2 and never used to choose anything:
val holds only the train layouts, where the cue table covers every label, so val cannot
choose between a cue table and a fallback.

Calls go through the shared cache (key: model, runtime, prompt and schema hashes) and are
counted. The prompts hold letter content and go to the local model only.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Final

from noticewise.evals.cache import JsonCache
from noticewise.evals.run import ModelPool
from noticewise.verify.config import CueTable
from noticewise.verify.cues import DeadlineType, Tagged
from noticewise.verify.verifier import PageInput
from noticewise.vision.jsonspan import JsonSpanError, Span, parse
from noticewise.vision.pipeline import canonical_sha256
from noticewise.vision.prompts import sha256
from noticewise.vision.runtime import GenOutput, GenRequest, ModelSpec, runtime_versions

FALLBACK_VERSION: Final = 1
MAX_TOKENS: Final = 24
OTHER: Final = "other"
TYPE_VALUES: Final = ("received_by", "postmarked_by", "not_stated")
ROLE_SYSTEM: Final = (
    "You read the words printed around one value on a letter and say what the value is. "
    "Answer with one of the listed names, or other."
)
TYPE_SYSTEM: Final = (
    "You read the OCR text of one page of a letter and say whether the response deadline "
    "printed on it is a date the response must be received by or a date it must be "
    "postmarked by. Answer not_stated if the page does not say."
)


def _enum_schema(key: str, values: Sequence[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {key: {"enum": list(values)}},
        "required": [key],
        "additionalProperties": False,
    }


@dataclass
class TextFallback:
    pool: ModelPool
    cache: JsonCache
    spec: ModelSpec
    cues: CueTable
    calls: int = 0
    hits: int = 0
    seconds: float = 0.0

    def _ask(self, system: str, user: str, key: str, values: Sequence[str]) -> str | None:
        schema = _enum_schema(key, values)
        request = GenRequest(system=system, user=user, schema=schema, max_tokens=MAX_TOKENS)
        parts = {
            "fallback": FALLBACK_VERSION,
            "model_repo": self.spec.repo,
            "model_revision": self.spec.revision,
            "runtime": runtime_versions(),
            "prompt_sha256": sha256(system, user),
            "schema_sha256": canonical_sha256(schema),
            "max_tokens": MAX_TOKENS,
            "decoding": "greedy",
        }

        def generate() -> dict[str, Any]:
            return self.pool.get(self.spec).generate(request).to_json()

        _, record, hit = self.cache.get_or_compute(parts, generate)
        output = GenOutput.from_json(record)
        if hit:
            self.hits += 1
        else:
            self.calls += 1
            self.seconds += output.latency_s
        try:
            root = parse(output.text)
        except JsonSpanError:
            return None
        node = root.get(key) if isinstance(root, dict) else None
        return node.value if isinstance(node, Span) and node.value in values else None

    def role(self, page: PageInput, tagged: Tagged, roles: Sequence[str]) -> str | None:
        del page  # the context words are enough; the page is not re-read
        options = sorted(self.cues.roles[tagged.occurrence.kind])
        if tagged.occurrence.kind == "date":
            options = sorted({*options, "item_deadline"})
        user = (
            f"Words before the value: {tagged.context}\n"
            f"The value: {tagged.occurrence.text}\n"
            f"Words after it on its line: {tagged.after}\n"
            f"Which of these is it: {', '.join(options)}, or {OTHER}?"
        )
        found = self._ask(ROLE_SYSTEM, user, "role", [*options, OTHER])
        return found if found in roles else (None if found in (None, OTHER) else found)

    def deadline_type(self, page: PageInput, tagged: Tagged) -> DeadlineType | None:
        text = "\n".join(line.text for line in page.roles.lines)
        user = (
            f"OCR text of the page:\n{text}\n\nThe response deadline on this page is "
            f"{tagged.occurrence.text}. Must the response be received by that date or "
            "postmarked by it?"
        )
        found = self._ask(
            TYPE_SYSTEM, user, "deadline_type", ["received_by", "postmarked_by", "not_stated"]
        )
        if found == "received_by":
            return "received_by"
        if found == "postmarked_by":
            return "postmarked_by"
        return None
