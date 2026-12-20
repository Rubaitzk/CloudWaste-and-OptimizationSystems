"""Compatibility shim: the analysis rules live in libs/analysis.py (shared by worker and API)."""
from libs.analysis import *  # noqa: F401,F403
from libs.analysis import HOURS_PER_MONTH, _ladder  # noqa: F401
