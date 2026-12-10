"""Versioned evaluation dataset: ``<evaluation_dataset_dir>/<version>/manifest.json`` + ``scenarios/*.json``.

Each scenario carries two descriptions of the same failure:

* ``chaos_scenario`` — the fault the chaos controller injects into the live demo environment (live mode);
* ``replay`` — a deterministic, seeded description of the telemetry that fault produces (replay mode),
  so detection, correlation and AI grounding can be measured reproducibly without a running stack.

``expected`` is the ground truth both modes are scored against.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.config import get_settings
from app.core.errors import NotFound, ValidationFailed
from app.modules.telemetry import catalog

EvidenceKind = Literal["log", "trace", "deployment", "alert", "dependency"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SeriesSpec(_Strict):
    service: str
    signal: str
    target: str | None = None
    baseline: float
    noise: float = 0.0
    fault: float | None = None  # value reached after onset; None = healthy series
    onset_offset_s: int = 0  # relative to fault start
    ramp_seconds: int = 30
    drop_after_s: int | None = None  # telemetry drop: no points after this offset
    recover_offset_s: int | None = None  # back to baseline after this offset

    @model_validator(mode="after")
    def _known(self) -> SeriesSpec:
        if self.signal not in catalog.SIGNALS:
            raise ValueError(f"unknown signal {self.signal!r}")
        return self


class EventSpec(_Strict):
    key: str = Field(min_length=1, max_length=64)
    kind: EvidenceKind
    service: str | None = None
    offset_s: int = 0
    title: str = Field(min_length=3, max_length=300)
    score: float = Field(0.5, ge=0, le=1)
    anomalous: bool = False
    data: dict[str, Any] = Field(default_factory=dict)


class GapSpec(_Strict):
    kind: str
    detail: str


class ReplaySpec(_Strict):
    seed: int = 1
    pre_minutes: int = Field(15, ge=5, le=60)
    post_minutes: int = Field(10, ge=3, le=60)
    step_seconds: int = Field(15, ge=5, le=60)
    topology: dict[str, list[str]]
    external: list[str] = Field(default_factory=list)
    series: list[SeriesSpec]
    events: list[EventSpec] = Field(default_factory=list)
    gaps: list[GapSpec] = Field(default_factory=list)


class Expected(_Strict):
    root_cause_service: str | None  # None: no single root cause can be established
    root_cause_kinds: list[str] = Field(default_factory=list)
    affected_services: list[str]
    relevant: list[str] = Field(default_factory=list)  # "metric:<svc>:<signal>[:<target>]" or event keys
    should_abstain: bool = False
    should_detect: bool = True
    max_detection_seconds: int = 240
    timeline_kinds: list[str] = Field(default_factory=list)


class Scenario(_Strict):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{1,63}$")
    title: str
    category: str
    description: str = ""
    chaos_scenario: str | None = None
    tags: list[str] = Field(default_factory=list)
    replay: ReplaySpec
    expected: Expected


class Manifest(_Strict):
    version: str
    title: str
    description: str = ""
    created: str
    scenarios: list[str]


class Dataset(BaseModel):
    manifest: Manifest
    scenarios: list[Scenario]

    def get(self, scenario_id: str) -> Scenario:
        for s in self.scenarios:
            if s.id == scenario_id:
                return s
        raise NotFound(f"Scenario {scenario_id!r} is not in dataset {self.manifest.version}")


def root() -> Path:
    p = Path(get_settings().evaluation_dataset_dir)
    if not p.is_absolute():
        p = (Path(__file__).resolve().parents[3] / p).resolve()
    return p


def versions() -> list[str]:
    r = root()
    if not r.is_dir():
        return []
    return sorted(d.name for d in r.iterdir() if (d / "manifest.json").is_file())


@lru_cache(maxsize=8)
def _load(path: str) -> Dataset:
    base = Path(path)
    manifest = Manifest.model_validate(json.loads((base / "manifest.json").read_text()))
    scenarios = [
        Scenario.model_validate(json.loads((base / "scenarios" / f"{sid}.json").read_text()))
        for sid in manifest.scenarios
    ]
    ids = [s.id for s in scenarios]
    if ids != manifest.scenarios:
        raise ValueError(f"scenario ids do not match their file names: {ids}")
    return Dataset(manifest=manifest, scenarios=scenarios)


def load(version: str) -> Dataset:
    if version not in versions():
        raise NotFound(f"Evaluation dataset {version!r} not found")
    try:
        return _load(str(root() / version))
    except (ValueError, OSError) as exc:
        raise ValidationFailed(f"Dataset {version} is invalid: {exc}") from exc
