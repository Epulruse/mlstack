"""mlstack — Experiment Tree Workflow plugin package.

Personal ML-research agent workflow: an agent explores an experiment space
recorded as an experiment lineage DAG (the Experiment Tree); the human steers
direction at Branch Decision Points.

Canonical project templates live in ``mlstack/templates`` (package data) and
are deployed by ``mlstack init`` (see :mod:`mlstack.scaffold`).
"""

from importlib.metadata import version

__version__ = version("mlstack")
