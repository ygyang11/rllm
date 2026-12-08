"""Repositories never collected: those of the benchmarks the model is evaluated on. Their code
after the benchmark was made already holds its answers."""

from __future__ import annotations

EXCLUDED = frozenset({
    # SWE-bench Verified
    "astropy/astropy", "django/django", "matplotlib/matplotlib", "mwaskom/seaborn",
    "pallets/flask", "psf/requests", "pydata/xarray", "pylint-dev/pylint", "pytest-dev/pytest",
    "scikit-learn/scikit-learn", "sphinx-doc/sphinx", "sympy/sympy",
    # SWE-bench Pro, public set
    "ansible/ansible", "internetarchive/openlibrary", "qutebrowser/qutebrowser",
    "element-hq/element-web", "NodeBB/NodeBB", "flipt-io/flipt", "navidrome/navidrome",
    "protonmail/webclients", "tutao/tutanota", "future-architect/vuls", "gravitational/teleport",
})
