"""Pure scaling decision logic (no Docker, no clock): state + signal + policy -> action. Unit-tested in tests/test_autoscaler.py.

Flapping prevention: separate scale-out / scale-in thresholds (hysteresis band), a breach must persist for the
configured time, a cool-down after any action, and both breach timers reset after an action.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import yaml


@dataclass
class SvcState:
    out_since: float | None = None      # when the signal first went above scale_out_above (None = not breaching)
    in_since: float | None = None       # when the signal first went below scale_in_below
    last_action_at: float = float("-inf")
    hold_until: float = float("-inf")   # pre-warm hold: no scale-in before this time


@dataclass
class Decision:
    action: str                         # "out" | "in" | "none"
    new: int
    reason: str
    breach_started: float | None = None
    extra: dict = field(default_factory=dict)


def load_policy(path: str | Path) -> dict:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def decide(replicas: int, value: float | None, cfg: dict, st: SvcState, now: float, compression: float = 1.0) -> Decision:
    """Decide one service. Mutates `st` (timers, last action). `compression` divides all policy durations."""
    lo, hi, step = int(cfg["min"]), int(cfg["max"]), int(cfg.get("step", 1))
    c = max(compression, 1e-9)
    if replicas < lo:
        st.last_action_at, st.out_since, st.in_since = now, None, None
        return Decision("out", lo, f"below minimum {lo}")
    if replicas > hi:
        st.last_action_at, st.out_since, st.in_since = now, None, None
        return Decision("in", hi, f"above maximum {hi} (cost runaway guard)")
    if value is None:
        return Decision("none", replicas, "no signal")

    out_th, in_th = float(cfg["scale_out_above"]), float(cfg["scale_in_below"])
    st.out_since = (st.out_since if st.out_since is not None else now) if value > out_th else None
    st.in_since = (st.in_since if st.in_since is not None else now) if value < in_th else None

    if now - st.last_action_at < float(cfg["cooldown_s"]) / c:
        return Decision("none", replicas, "cooldown")

    if st.out_since is not None and now - st.out_since >= float(cfg["scale_out_for_s"]) / c:
        if replicas >= hi:
            return Decision("none", replicas, f"at maximum {hi}", st.out_since)
        started = st.out_since
        st.last_action_at, st.out_since, st.in_since = now, None, None
        return Decision("out", min(hi, replicas + step),
                        f"{cfg['signal']}={value:.2f} > {out_th:g} for >= {float(cfg['scale_out_for_s']) / c:.0f}s", started)

    if st.in_since is not None and now - st.in_since >= float(cfg["scale_in_for_s"]) / c:
        if replicas <= lo:
            return Decision("none", replicas, f"at minimum {lo}")
        if now < st.hold_until:
            return Decision("none", replicas, "pre-warm hold")
        started = st.in_since
        st.last_action_at, st.out_since, st.in_since = now, None, None
        return Decision("in", max(lo, replicas - int(cfg.get("scale_in_step", step))),
                        f"{cfg['signal']}={value:.2f} < {in_th:g} for >= {float(cfg['scale_in_for_s']) / c:.0f}s", started)
    return Decision("none", replicas, "within band")


def prewarm_due(now_dt: datetime, policy: dict, fired: set[str]) -> dict | None:
    """Return the pre-warm entry due at `now_dt` (UTC) once per day, recording it in `fired`."""
    for i, entry in enumerate(policy.get("prewarm", []) or []):
        if now_dt.weekday() not in entry.get("cron_weekdays", []):
            continue
        hh, mm = (int(x) for x in entry["at_utc"].split(":"))
        key = f"{i}:{now_dt.date().isoformat()}"
        if (now_dt.hour, now_dt.minute) >= (hh, mm) and now_dt.hour == hh and key not in fired:
            fired.add(key)
            return entry
    return None
