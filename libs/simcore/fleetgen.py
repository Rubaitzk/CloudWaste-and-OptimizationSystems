"""Company fleets for web sign-up: same deterministic demand model as make_fleet, with a chosen size mix, dev/test share
and readable VM names (web-prod-03, etl-dev-01, ...) so a demo company looks like a real estate of servers."""
from __future__ import annotations

import random

from .model import TYPES

ROLES = ["web", "api", "batch", "cache", "reports", "etl", "search", "queue", "auth", "billing", "media", "ml"]
TEAMS = ["platform", "payments", "data", "growth", "search", "mobile"]
# default mix = Assignment 1 fleet shares (16/14/8/2 of 40)
DEFAULT_MIX = {t[0]: t[3] for t in TYPES}
PROFILE_WEIGHTS = {"steady": 3, "bursty": 2, "diurnal": 3, "idle": 1.5}


def make_company_fleet(n: int, seed: int, mix: dict | None = None, devtest_share: float = 0.3) -> list[dict]:
    rnd = random.Random(seed * 104729 + 7)
    mix = {k: float(v) for k, v in (mix or DEFAULT_MIX).items() if k in DEFAULT_MIX and float(v) > 0} or DEFAULT_MIX
    types = {t[0]: t for t in TYPES}
    names = list(mix)
    counters: dict[str, int] = {}
    fleet = []
    for _ in range(n):
        t = types[rnd.choices(names, weights=[mix[k] for k in names])[0]]
        env = "dev/test" if rnd.random() < devtest_share else "production"
        role = rnd.choice(ROLES)
        stem = f"{role}-{'dev' if env == 'dev/test' else 'prod'}"
        counters[stem] = counters.get(stem, 0) + 1
        prof = rnd.choices(list(PROFILE_WEIGHTS), weights=list(PROFILE_WEIGHTS.values()))[0]
        fleet.append(dict(
            vm_id=f"{stem}-{counters[stem]:02d}", instance_type=t[0], vcpu=t[1], mem=t[2], profile=prof,
            need_cpu=t[1] * rnd.uniform(0.08, 0.60), need_mem=t[2] * rnd.uniform(0.15, 0.65), seed=seed,
            env=env, owner=f"team-{rnd.choice(TEAMS)}", phase=rnd.uniform(0, 6.28),
        ))
    return fleet
