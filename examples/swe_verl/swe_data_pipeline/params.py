"""params.yaml in the data directory: what each stage produces. Missing entries take the
defaults below, which params.example.yaml lists."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, Field, StringConstraints, ValidationError, field_validator

from swe_data_pipeline import languages

Range = tuple[int | None, int | None]            # [low, high]; null for no bound
Month = Annotated[str, StringConstraints(pattern=r"^\d{4}-\d{2}$")]
Months = tuple[Month | None, Month | None]       # ["YYYY-MM", "YYYY-MM"], both inclusive
Bucket = Literal["<15m", "15m-1h", "1h-4h", ">4h"]


class Strict(BaseModel):
    model_config = {"extra": "forbid"}


class Sizes(Strict):
    code: Range
    test: Range


class Collect(Strict):
    language: str = "python"
    licenses: list[str] = ["MIT", "Apache-2.0", "BSD-3-Clause", "BSD-2-Clause", "ISC"]
    stars: Range = (100, None)
    repo_created: Months = (None, None)
    repo_pushed: Months = ("2025-06", None)
    pr_merged: Months = ("2024-07", "2026-07")
    files: Sizes = Sizes(code=(1, 15), test=(1, 10))
    lines: Sizes = Sizes(code=(10, 500), test=(1, 1000))
    issue_chars: Range = (100, 8000)
    per_repo: int = Field(default=50, ge=1)
    repos: list[str] | None = None               # owner/name; skips the repository search
    limit: int | None = Field(default=None, ge=0)   # candidates this round at most

    @field_validator("language")
    @classmethod
    def _registered(cls, name: str) -> str:
        languages.get(name)
        return name


class Build(Strict):
    limit: int | None = Field(default=None, ge=0)


class Judge(Strict):
    enabled: bool = True
    concurrency: int = Field(default=16, ge=1)
    limit: int | None = Field(default=None, ge=0)


class Review(Strict):
    enabled: bool = True
    limit: int | None = Field(default=None, ge=0)


class Extra(Strict):
    name: str
    text: str


class LongHorizon(Strict):
    types: Range = (3, None)
    difficulty: tuple[Bucket | None, Bucket | None] = ("1h-4h", None)


class Analysis(Strict):
    enabled: bool = True
    extra_requirements: list[Extra] = []
    long_horizon: LongHorizon | None = LongHorizon()   # null: label every task, keep them all
    limit: int | None = Field(default=None, ge=0)


class Params(Strict):
    collect: Collect = Collect()
    build: Build = Build()
    judge: Judge = Judge()
    review: Review = Review()
    analysis: Analysis = Analysis()

    def enabled(self, stage: str) -> bool:
        """Whether stage is on: collect and build always are, and rebuild goes with review."""
        section = getattr(self, "review" if stage == "rebuild" else stage)
        return getattr(section, "enabled", True)


def load(path: Path) -> Params:
    """params.yaml, or all defaults if there is none. Raises ValueError if it is invalid."""
    if not path.is_file():
        return Params()
    try:
        data = yaml.safe_load(path.read_text()) or {}
    except yaml.YAMLError as e:
        raise ValueError(f"{path}: invalid yaml: {e}") from e
    try:
        return Params.model_validate(data)
    except ValidationError as e:
        problems = "; ".join(f"{'.'.join(map(str, err['loc']))}: {err['msg']}"
                             for err in e.errors())
        raise ValueError(f"{path}: {problems}") from e
