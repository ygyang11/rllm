"""The languages tasks can be made in. To add one, write <language>.py and <language>.Dockerfile
beside python's and register it here."""

from __future__ import annotations

from swe_data_pipeline.languages.base import Language
from swe_data_pipeline.languages.python import PYTHON

LANGUAGES: dict[str, Language] = {"python": PYTHON}


def get(name: str) -> Language:
    """The language params.yaml names. Raises ValueError for one not registered."""
    if name not in LANGUAGES:
        raise ValueError(f"unknown language '{name}'; known: {', '.join(sorted(LANGUAGES))}")
    return LANGUAGES[name]
