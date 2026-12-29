"""Session fixtures for the Step 7 tests (a plugin, see tests/conftest.py).

``verify_ws`` is a Step 7 workspace: the 6-notice printset dataset of ``built`` plus a
held-out 2A run of three notices (layouts A, E and F) that becomes test_v2; an eval config
with every path in a temporary folder that keeps the repo's frozen Step 3 settings; a
verify config with its paths there too; and both simulated sets. ``FakeModels`` answers
every request a Step 7 run makes (extractions, retries and the fallback) from ground truth.
No model is ever loaded.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
import yaml

from noticewise.data.config import DataConfig
from noticewise.data.dataset.build import build_dataset, read_splits
from noticewise.data.dataset.items import NoticeSource
from noticewise.data.dataset.schema import Item
from noticewise.data.generate import RunResult, generate_run
from noticewise.data.photos.config import PhotosConfig
from noticewise.data.photos.ingest import IngestResult
from noticewise.data.photos.printset import PrintsetResult
from noticewise.data.schema import Notice
from noticewise.evals.config import EvalConfig, load_eval_config
from noticewise.evals.run import SIMULATED_ITEMS, GeneratorFactory
from noticewise.evals.simulated import build_simulated as build_step3_simulated
from noticewise.verify.config import VerifyConfig, load_verify_config
from noticewise.verify.simulated import build_simulated, read_simulated
from noticewise.vision.fake import ROLE_FIELDS, FakeGenerator
from noticewise.vision.runtime import GenOutput, GenRequest, ModelSpec
from noticewise.vision.schema import FIELD_NAMES, NOT_ON_PAGE
from tests.conftest import REPO_ROOT
from tests.fixtures.dataset import dataset_config
from tests.fixtures.evals import eval_config_raw

V2_LAYOUTS = ("layout_a_letter", "layout_e_two_column", "layout_f_staggered_table")
FIELD_ROLES = {v: k for k, v in ROLE_FIELDS.items()}
CHUNK = 4


@pytest.fixture(scope="session")
def v2_run(data_cfg: DataConfig, tmp_path_factory: pytest.TempPathFactory) -> RunResult:
    out = tmp_path_factory.mktemp("v2_run") / "s9-n3"
    return generate_run(data_cfg, n=3, seed=9, out=out, layouts=V2_LAYOUTS)


class FakeModels:
    """Extraction requests go to ``FakeGenerator``; a retry (one field) is answered with the
    field's printed text on that page, or NOT_ON_PAGE; a fallback question gets ``other``
    or ``not_stated``."""

    def __init__(
        self,
        items: Mapping[str, Item],
        notices: Mapping[str, Notice],
        spec: ModelSpec,
        corrupt: float = 0.3,
    ) -> None:
        self.extract = FakeGenerator(items, notices, corrupt=corrupt, spec=spec)
        self.items, self.notices, self.spec = items, notices, spec
        self.calls: list[str] = []

    def _out(self, data: dict[str, Any]) -> GenOutput:
        text = json.dumps(data)
        chunks = tuple(text[i : i + CHUNK] for i in range(0, len(text), CHUNK))
        return GenOutput(
            text, chunks, tuple(0.97 for _ in chunks), 10, len(chunks), 0.5, 0.1, "stop"
        )

    def generate(self, request: GenRequest) -> GenOutput:
        props = request.schema["properties"]
        if set(FIELD_NAMES) <= set(props):
            self.calls.append("extract")
            return self.extract.generate(request)
        if "role" in props:
            self.calls.append("fallback_role")
            return self._out({"role": "other"})
        if list(props) == ["deadline_type"]:
            self.calls.append("fallback_type")
            return self._out({"deadline_type": "not_stated"})
        self.calls.append("retry")
        name = next(k for k in props if k != "deadline_type")
        item = self.items[request.item_id]
        role = FIELD_ROLES[name]
        seen = next((f for f in item.fields if f.role == role and f.in_frame == "full"), None)
        box_key = next(k for k in props[name]["properties"] if k != "value")
        out: dict[str, Any] = {name: {"value": seen.text if seen else NOT_ON_PAGE, box_key: []}}
        if "deadline_type" in props:
            out["deadline_type"] = self.notices[item.notice_id].fields.deadline_type
        return self._out(out)


@dataclass
class VerifyWorkspace:
    base: Path
    eval_file: Path
    verify_file: Path
    eval_cfg: EvalConfig
    cfg: VerifyConfig
    items: dict[str, Item]
    notices: dict[str, Notice]
    sources: dict[str, NoticeSource]

    def factory(self, *, corrupt: float = 0.3) -> GeneratorFactory:
        def make(spec: ModelSpec) -> FakeModels:
            return FakeModels(self.items, self.notices, spec, corrupt)

        return make  # type: ignore[return-value]

    def reload(self) -> VerifyConfig:
        self.cfg = load_verify_config(self.verify_file, root=REPO_ROOT)
        return self.cfg


def write_configs(base: Path, dataset: Path, curated: Path | None) -> tuple[Path, Path]:
    raw = eval_config_raw(base, dataset, curated)
    repo = yaml.safe_load((REPO_ROOT / "configs" / "eval.yaml").read_text(encoding="utf-8"))
    raw["frozen"] = repo["frozen"]  # verify reads the frozen Step 3 settings and tau
    eval_file = base / "eval.yaml"
    eval_file.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    text = (REPO_ROOT / "configs" / "verify.yaml").read_text(encoding="utf-8")
    vraw = yaml.safe_load(text.partition("# --- frozen")[0])
    vraw["eval_config"] = str(eval_file)
    vraw["paths"] = {
        "simulated": str(base / "simulated_test_v2"),
        "runs": str(base / "verify_runs"),
        "results": str(base / "results"),
    }
    verify_file = base / "verify.yaml"
    verify_file.write_text(yaml.safe_dump(vraw, sort_keys=False), encoding="utf-8")
    return eval_file, verify_file


@pytest.fixture(scope="session")
def verify_dataset(
    printset: PrintsetResult,
    ds_ingest: IngestResult,
    ds_photos_cfg: PhotosConfig,
    v2_run: RunResult,
    tmp_path_factory: pytest.TempPathFactory,
) -> tuple[Path, Any]:
    out = tmp_path_factory.mktemp("verify_dataset") / "ds"
    cfg = dataset_config(
        out,
        printsets=[printset.out],
        curated=ds_ingest.out,
        sources={"held_out_runs": {str(v2_run.out): "test_v2"}},
    )
    build_dataset(cfg, ds_photos_cfg, root=REPO_ROOT)
    return out, cfg


@pytest.fixture(scope="session")
def verify_ws(
    verify_dataset: tuple[Path, Any],
    ds_ingest: IngestResult,
    tmp_path_factory: pytest.TempPathFactory,
) -> VerifyWorkspace:
    dataset, dataset_cfg = verify_dataset
    base = tmp_path_factory.mktemp("verify_ws")
    eval_file, verify_file = write_configs(base, dataset, ds_ingest.out)
    eval_cfg = load_eval_config(eval_file, root=REPO_ROOT)
    cfg = load_verify_config(verify_file, root=REPO_ROOT)
    build_step3_simulated(eval_cfg, dataset_cfg, REPO_ROOT)
    build_simulated(cfg, eval_cfg, dataset_cfg, REPO_ROOT)
    items, sources = read_splits(dataset, REPO_ROOT)
    step3_sim = [
        Item.model_validate_json(x)
        for x in (eval_cfg.paths.simulated / SIMULATED_ITEMS)
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    v2_sim, _ = read_simulated(cfg)
    by_id = {i.item_id: i for i in [*items, *step3_sim, *v2_sim]}
    notices = {k: v.notice for k, v in sources.items()}
    return VerifyWorkspace(
        base, eval_file, verify_file, eval_cfg, cfg, by_id, notices, dict(sources)
    )
