"""Re-simulate a fleet under proposed capacity/schedule changes using the deterministic demand model."""
from __future__ import annotations

import math
from datetime import timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .model import HOURS_PER_MONTH, demand, observe


def _zone(tz_name: str | None):
    try:
        return ZoneInfo(tz_name or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        return timezone.utc


def is_off_hours(ts, tz_name: str | None = "UTC") -> bool:
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    local = ts.astimezone(_zone(tz_name))
    return local.weekday() >= 5 or local.hour < 8 or local.hour >= 20


def percentile(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    xs = sorted(values)
    k = (len(xs) - 1) * q
    lo, hi = math.floor(k), math.ceil(k)
    if lo == hi:
        return float(xs[lo])
    return float(xs[lo] + (xs[hi] - xs[lo]) * (k - lo))


def simulate_whatif(
    models: list[dict],
    timestamps: list,
    catalog: dict,
    new_types: dict[str, str] | None = None,
    scheduled_off: set[str] | None = None,
    tz_name: str | None = "UTC",
) -> dict:
    """Measure cost, utilisation, risk and saturation before/after over the given timestamps.

    `models` rows need vm_id, instance_type, seed, profile, need_cpu, need_mem, phase, env.
    `catalog` maps instance_type -> {vcpu, mem_gb, hourly_usd}.
    For scheduled-off VMs, off-hours are treated as stopped (excluded from after-utilisation); risk is the share
    of off-hour samples whose CPU demand would exceed 10% of the current capacity (the S3 guard definition).
    """
    new_types = new_types or {}
    scheduled_off = scheduled_off or set()
    cost_before = cost_after = 0.0
    before_cpu: list[float] = []
    after_cpu: list[float] = []
    before_above = before_sat = after_above = after_sat = 0
    before_total = after_total = 0
    off_total = off_busy = 0
    changed = 0
    vm_results = []

    for vm in models:
        cur = catalog[vm["instance_type"]]
        cur_vcpu, cur_mem, cur_hourly = float(cur["vcpu"]), float(cur["mem_gb"]), float(cur["hourly_usd"])
        target = new_types.get(vm["vm_id"], vm["instance_type"])
        new = catalog[target]
        new_vcpu, new_mem = float(new["vcpu"]), float(new["mem_gb"])
        is_scheduled = vm["vm_id"] in scheduled_off
        is_changed = target != vm["instance_type"] or is_scheduled
        if is_changed:
            changed += 1

        vm_before_cost = cur_hourly * HOURS_PER_MONTH
        on_samples = 0
        vm_after_util_sum = 0.0
        vm_after_n = 0
        vm_before_util_sum = 0.0

        for ts in timestamps:
            off = is_off_hours(ts, tz_name) if is_scheduled else False
            c_b, m_b, sat_b, dcpu, dmem = observe(vm, ts, cur_vcpu, cur_mem)
            before_cpu.append(c_b)
            before_total += 1
            before_above += int(c_b > 85.0 or m_b > 85.0)
            before_sat += int(sat_b)
            vm_before_util_sum += c_b

            if is_scheduled:
                # Occupied in on-hours; stopped in off-hours. Off-hours demand is measured against current capacity.
                off_cpu = 100.0 * dcpu / cur_vcpu if cur_vcpu else 100.0
                if off:
                    off_total += 1
                    off_busy += int(off_cpu >= 10.0)
                    continue
                on_samples += 1

            c_a, m_a, sat_a, _, _ = observe(vm, ts, new_vcpu, new_mem)
            after_cpu.append(c_a)
            after_total += 1
            after_above += int(c_a > 85.0 or m_a > 85.0)
            after_sat += int(sat_a)
            vm_after_util_sum += c_a
            vm_after_n += 1

        on_fraction = (on_samples / len(timestamps)) if (is_scheduled and timestamps) else 1.0
        vm_after_cost = new["hourly_usd"] * HOURS_PER_MONTH * on_fraction
        cost_before += vm_before_cost
        cost_after += vm_after_cost
        vm_results.append({
            "vm_id": vm["vm_id"], "current_type": vm["instance_type"], "after_type": target,
            "scheduled_off": is_scheduled, "cost_before": round(vm_before_cost, 2),
            "cost_after": round(vm_after_cost, 2),
            "avg_cpu_before": round(vm_before_util_sum / len(timestamps), 2) if timestamps else 0.0,
            "avg_cpu_after": round(vm_after_util_sum / vm_after_n, 2) if vm_after_n else 0.0,
        })

    is_schedule_only = bool(scheduled_off) and not new_types
    if is_schedule_only:
        risk_before = 100.0 * off_busy / off_total if off_total else 0.0
        risk_after = risk_before
    else:
        risk_before = 100.0 * before_above / before_total if before_total else 0.0
        risk_after = 100.0 * after_above / after_total if after_total else 0.0
    sat_before = 100.0 * before_sat / before_total if before_total else 0.0
    sat_after = 100.0 * after_sat / after_total if after_total else 0.0

    return {
        "cost_before": round(cost_before, 2),
        "cost_after": round(cost_after, 2),
        "avg_cpu_before": round(sum(before_cpu) / len(before_cpu), 2) if before_cpu else 0.0,
        "avg_cpu_after": round(sum(after_cpu) / len(after_cpu), 2) if after_cpu else 0.0,
        "p95_cpu_before": round(percentile(before_cpu, 0.95), 2),
        "p95_cpu_after": round(percentile(after_cpu, 0.95), 2),
        "perf_risk_before_pct": round(risk_before, 2),
        "perf_risk_after_pct": round(risk_after, 2),
        "saturated_before_pct": round(sat_before, 2),
        "saturated_after_pct": round(sat_after, 2),
        "vms_changed": changed,
        "vm_results": vm_results,
    }
