"""Deterministic synthetic cloud demand model (pure Python, no numpy)."""
from .model import (  # noqa: F401
    HOURS_PER_MONTH,
    PROFILES,
    TYPES,
    demand,
    make_fleet,
    observe,
    sample,
    vm_model,
)
from .whatif import is_off_hours, percentile, simulate_whatif  # noqa: F401
