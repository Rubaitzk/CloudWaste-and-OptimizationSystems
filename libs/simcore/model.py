"""Deterministic demand model for the simulated VM fleet.

Demand is generated in absolute units (vCPU, GB) from `(seed, vm_id, timestamp)` using hashing, not sequential
random state. Utilization is derived from demand divided by the capacity currently purchased for the VM.
The legacy `sample(vm, ts, rnd)` path is kept only for the Stage 1 golden-snapshot test.
"""
from __future__ import annotations

import hashlib
import math
import random
from datetime import datetime, timezone

HOURS_PER_MONTH = 730
TYPES = [("m5.large", 2, 8, 16), ("m5.xlarge", 4, 16, 14), ("m5.2xlarge", 8, 32, 8), ("m5.4xlarge", 16, 64, 2)]
PROFILES = ["steady", "bursty", "diurnal", "idle"]


def _unit(*parts) -> float:
    h = hashlib.blake2b("|".join(str(p) for p in parts).encode("utf-8"), digest_size=8).digest()
    return int.from_bytes(h, "big") / float(1 << 64)


def _gauss(*parts, sigma: float = 1.0) -> float:
    u1 = max(1e-12, _unit("u1", *parts))
    u2 = _unit("u2", *parts)
    return math.sqrt(-2.0 * math.log(u1)) * math.cos(2.0 * math.pi * u2) * sigma


def _utc_key(ts: datetime) -> str:
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(timezone.utc).isoformat(timespec="seconds")


def make_fleet(n: int, seed: int) -> list[dict]:
    rnd = random.Random(seed)
    fleet = []
    for i in range(n):
        t = rnd.choices(TYPES, weights=[x[3] for x in TYPES])[0]
        prof = rnd.choices(PROFILES, weights=[3, 2, 3, 1.5])[0]
        need_cpu = t[1] * rnd.uniform(0.08, 0.60)
        need_mem = t[2] * rnd.uniform(0.15, 0.65)
        fleet.append(dict(
            vm_id=f"vm-{seed}-{i:05d}", instance_type=t[0], vcpu=t[1], mem=t[2], profile=prof,
            need_cpu=need_cpu, need_mem=need_mem, seed=seed,
            env="dev/test" if rnd.random() < 0.3 else "production", owner=f"team-{rnd.randint(1, 6)}",
            phase=rnd.uniform(0, 6.28),
        ))
    return fleet


def vm_model(vm: dict) -> dict:
    return {
        "vm_id": vm["vm_id"], "seed": int(vm.get("seed", 0)), "profile": vm["profile"],
        "need_cpu": float(vm["need_cpu"]), "need_mem": float(vm["need_mem"]), "phase": float(vm.get("phase", 0.0)),
    }


def _shape_factor(vm: dict, ts: datetime) -> float:
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    ts = ts.astimezone(timezone.utc)
    h = ts.hour + ts.minute / 60.0 + ts.second / 3600.0
    weekend = ts.weekday() >= 5
    p = vm["profile"]
    key = (int(vm.get("seed", 0)), vm["vm_id"], _utc_key(ts))
    if p == "steady":
        f = 1.0 + _gauss(*key, "steady", sigma=0.05)
    elif p == "bursty":
        burst = _unit(*key, "burst") < 0.04
        f = 0.25 + ((1.8 + 1.4 * _unit(*key, "burst-mag")) if burst else 0.0) + _gauss(*key, "burst-noise", sigma=0.03)
    elif p == "diurnal":
        f = 0.15 + 0.85 * max(0.0, math.sin((h - 6) / 12 * math.pi)) * (0.35 if weekend else 1.0)
        f += _gauss(*key, "diurnal-noise", sigma=0.03)
    else:
        f = 0.04 + abs(_gauss(*key, "idle-noise", sigma=0.01))
    if vm.get("env") == "dev/test" and p != "steady" and (weekend or h < 8 or h >= 20):
        f *= 0.05
    return max(f, 0.0)


def demand(vm: dict, ts: datetime) -> tuple[float, float]:
    """Absolute demand in (vCPU, GB) for a VM model at a UTC timestamp."""
    f = _shape_factor(vm, ts)
    key = (int(vm.get("seed", 0)), vm["vm_id"], _utc_key(ts), "mem")
    need_cpu = float(vm["need_cpu"])
    need_mem = float(vm["need_mem"])
    cpu_vcpu = max(0.0, need_cpu * f)
    mem_gb = max(0.0, need_mem * (0.9 + 0.1 * f) + _gauss(*key, sigma=0.05))
    return cpu_vcpu, mem_gb


def observe(vm: dict, ts: datetime, vcpu: float, mem_gb: float) -> tuple[float, float, bool, float, float]:
    """Return (cpu_pct, mem_pct, saturated, demand_vcpu, demand_mem_gb) for a purchased capacity."""
    dcpu, dmem = demand(vm, ts)
    if vcpu <= 0:
        cpu_pct = 100.0
    else:
        cpu_pct = max(0.0, min(100.0, 100.0 * dcpu / vcpu))
    if mem_gb <= 0:
        mem_pct = 100.0
    else:
        mem_pct = max(1.0, min(100.0, 100.0 * dmem / mem_gb))
    return round(cpu_pct, 2), round(mem_pct, 2), (dcpu > vcpu or dmem > mem_gb), dcpu, dmem


def _legacy_sample(vm: dict, ts: datetime, rnd: random.Random) -> tuple[float, float]:
    h = ts.hour + ts.minute / 60
    weekend = ts.weekday() >= 5
    p = vm["profile"]
    if p == "steady":
        f = 1.0 + rnd.gauss(0, 0.05)
    elif p == "bursty":
        f = 0.25 + (rnd.uniform(1.8, 3.2) if rnd.random() < 0.04 else 0) + rnd.gauss(0, 0.03)
    elif p == "diurnal":
        f = 0.15 + 0.85 * max(0, math.sin((h - 6) / 12 * math.pi)) * (0.35 if weekend else 1.0) + rnd.gauss(0, 0.03)
    else:
        f = 0.04 + abs(rnd.gauss(0, 0.01))
    if vm["env"] == "dev/test" and p != "steady" and (weekend or h < 8 or h >= 20):
        f *= 0.05
    cpu = max(0.0, min(100.0, 100 * vm["need_cpu"] * max(f, 0) / vm["vcpu"]))
    mem = max(1.0, min(100.0, 100 * vm["need_mem"] * (0.9 + 0.1 * max(f, 0)) / vm["mem"] + rnd.gauss(0, 0.5)))
    return round(cpu, 2), round(mem, 2)


def sample(vm: dict, ts: datetime, rnd: random.Random | None = None) -> tuple[float, float]:
    """Observed (cpu_pct, mem_pct): deterministic by default, legacy seeded RNG when `rnd` is supplied."""
    if rnd is not None:
        return _legacy_sample(vm, ts, rnd)
    cpu, mem, _, _, _ = observe(vm, ts, float(vm["vcpu"]), float(vm["mem"]))
    return cpu, mem
