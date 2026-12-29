"""``configs/verify.yaml``: the cue table, the val knob, ablations and the frozen settings.

Like ``configs/eval.yaml`` the file has two parts. Everything above the frozen marker is
written by hand and hashed; the block below it is written only by ``noticewise verify
freeze``. A test run is refused unless that block exists and nothing it hashed changed:
this file's hand-written part, the verifier code, the Step 3 scorer files and the Step 3
config (``configs/eval.yaml``, which supplies the models, the frozen Step 3 settings, the
selection rule and the paths).
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Final, Literal, Self

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    ValidationInfo,
    field_validator,
    model_validator,
)

from noticewise.config import ROOT_CONTEXT_KEY, ConfigError, find_project_root
from noticewise.config import resolve_against_root as _resolve

DEFAULT_VERIFY_CONFIG: Final = Path("configs") / "verify.yaml"
FROZEN_MARKER: Final = "# --- frozen: written by noticewise verify freeze; do not edit by hand ---"

ValueKind = Literal["date", "money", "id", "phone"]
TraceMode = Literal["exact", "fuzzy"]
Ablation = Literal["no_retry", "oracle_roles", "text_fallback", "conservative_type"]
VerifySplit = Literal["val", "test", "test_unseen_layout", "test_v2"]
VALUE_KINDS: Final[tuple[ValueKind, ...]] = ("date", "money", "id", "phone")
DUE: Final = "due"  # a column-header cue: resolved per page (cues.py)


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Paths(_Frozen):
    simulated: Path  # test_v2 simulated photos (evaluation only)
    runs: Path  # per split, pipeline and setting
    results: Path  # report, ledger, metrics, crops

    @field_validator("simulated", "runs", "results", mode="after")
    @classmethod
    def _resolve(cls, value: Path, info: ValidationInfo) -> Path:
        return _resolve(value, info)


class CueTable(_Frozen):
    """Label phrases per value kind and 2A role, written from train pages only.

    Phrases are matched as whole words after lower-casing and replacing every character
    that is not a letter or digit by a space, so OCR punctuation does not matter.
    """

    roles: dict[ValueKind, dict[str, tuple[str, ...]]]
    # Column headers above a table of dates (and the same words right before a date). A
    # date under one is a response deadline when every such date on the page is the same,
    # else an item deadline.
    due: tuple[str, ...]
    # Deadline-type cues: word stems, matched at a word start.
    received_by: tuple[str, ...] = Field(min_length=1)
    postmarked_by: tuple[str, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _phrases(self) -> Self:
        for kind, table in self.roles.items():
            for role, phrases in table.items():
                if not phrases or any(not p.strip() for p in phrases):
                    raise ValueError(f"cues for {kind}/{role} must be non-empty phrases")
        missing = sorted(set(VALUE_KINDS) - set(self.roles))
        if missing:
            raise ValueError(f"the cue table needs every value kind; missing {missing}")
        return self


class Context(_Frozen):
    lines_above: int = Field(ge=0, le=4)
    # A line counts as above when its bottom is at most this many median line heights
    # above the top of the line below it.
    max_gap_lines: float = Field(gt=0)
    # Lines checked above a value at most, counting table rows skipped on the way.
    max_walk: int = Field(ge=1)


class Retry(_Frozen):
    max_tokens: int = Field(ge=16)


class Stage(_Frozen):
    knob: Literal["trace"]
    values: tuple[TraceMode, ...] = Field(min_length=1)


class Selection(_Frozen):
    """The val rule: Step 3's (``evals/select.py``) on the pooled sources, then tau on the
    winner from ``configs/eval.yaml``'s grid and target."""

    stages: tuple[Stage, ...] = Field(min_length=1)
    sources: tuple[Literal["clean", "simulated"], ...] = Field(min_length=1)


class Simulated(_Frozen):
    version: int = Field(ge=1)
    salt: str = Field(min_length=8)
    splits: tuple[Literal["test_v2"], ...]


class LayoutSets(_Frozen):
    """How test_v2 is reported: never pooled across these groups."""

    seen: tuple[str, ...]  # fresh notices, layouts seen in training
    seen_during_design: tuple[str, ...]  # layout E: its failures shaped this design
    unseen: tuple[str, ...]  # layout G: unseen by the models and the verifier's design


class FrozenPipeline(_Frozen):
    trace: TraceMode
    tau: float = Field(ge=0, lt=1)
    tau_note: str = ""


class FrozenBlock(_Frozen):
    config_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    code_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    scorer_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    eval_config_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    frozen_at: str
    ocr_llm: FrozenPipeline | None = None
    vlm: FrozenPipeline | None = None


class VerifyConfig(_Frozen):
    version: int = Field(ge=1)
    eval_config: Path
    paths: Paths
    cues: CueTable
    context: Context
    retry: Retry
    selection: Selection
    ablations: tuple[Ablation, ...]
    fallback_model: str  # the text model of the text_fallback ablation (configs/eval.yaml)
    simulated: Simulated
    layout_sets: LayoutSets
    frozen: FrozenBlock | None = None
    config_sha256: str = ""  # of the hand-written part; filled in by the loader

    @field_validator("eval_config", mode="after")
    @classmethod
    def _resolve_eval(cls, value: Path, info: ValidationInfo) -> Path:
        return _resolve(value, info)


def split_config_text(text: str) -> tuple[str, str]:
    head, marker, tail = text.partition(FROZEN_MARKER)
    return head, (marker + tail) if marker else ""


def config_sha256(text: str) -> str:
    return hashlib.sha256((split_config_text(text)[0].rstrip() + "\n").encode()).hexdigest()


def config_path(root: Path, path: Path | None = None) -> Path:
    return path if path is not None else root / DEFAULT_VERIFY_CONFIG


def parse_verify_config(text: str, root: Path, where: str = "verify config") -> VerifyConfig:
    try:
        raw: Any = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ConfigError(f"{where} is not valid YAML: {exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigError(f"{where} must be a mapping")
    raw["config_sha256"] = config_sha256(text)
    try:
        return VerifyConfig.model_validate(raw, context={ROOT_CONTEXT_KEY: root})
    except ValidationError as exc:
        raise ConfigError(f"{where} is invalid:\n{exc}") from exc


def load_verify_config(path: Path | None = None, *, root: Path | None = None) -> VerifyConfig:
    project_root = root if root is not None else find_project_root()
    file = config_path(project_root, path)
    try:
        text = file.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise ConfigError(f"{file} not found") from exc
    return parse_verify_config(text, project_root, str(file))
