"""Python: which files are tests, by pytest's conventions, its dependency files, and
python.Dockerfile."""

from __future__ import annotations

import re
from pathlib import Path

from swe_data_pipeline.languages.base import Language

PYTHON = Language(
    sources=(".py",),
    tests=re.compile(r"(^|/)(tests?|testing)/|(^|/)(test_[^/]*|[^/]*_test)\.py$"
                     r"|(^|/)conftest\.py$"),
    runnable=re.compile(r"(^|/)(test_[^/]*|[^/]*_test)\.py$"),
    dependencies=("pyproject.toml", "setup.py", "setup.cfg", "requirements*.txt", "requirements/*",
                  "tox.ini", "environment*.yml", "Pipfile"),
    dockerfile=Path(__file__).with_name("python.Dockerfile"),
)
