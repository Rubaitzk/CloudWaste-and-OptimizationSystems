"""Pure analysis logic (no database access) so it can be unit-tested.

Inputs are small per-VM tables produced by SQL aggregation in worker.py:
  stats  : one row per VM  (avg/p95/p99/peak cpu+mem, history length, off-hours load ...)
  cat    : price catalogue indexed by instance_type (vcpu, mem_gb, hourly_usd, size_rank)
Rules and strategy parameters follow Table 6 of the Assignment 2 report.
"""
import os
import pandas as pd

HOURS_PER_MONTH = 730


def default_cfg() -> dict:
    hist = float(os.getenv("MIN_HISTORY_DAYS", "14"))      # lower it for short demos / tests
    return dict(
        idle_avg=5.0, idle_peak=10.0, idle_days=min(7.0, hist),
        over_avg=30.0, over_mem_peak=50.0, over_days=hist,
        sat_threshold=85.0, under_pct=2.0,
        s1_guard=85.0,
        s2_headroom=float(os.getenv("S2_HEADROOM", "1.20")), s2_days=hist,   # rolling-update demo parameter
        s3_off_avg=5.0, s3_off_peak=10.0, s3_off_fraction=108 / 168,   # nights 20:00-08:00 + weekends (UTC)
    )


def monthly_cost(instance_type: str, cat: pd.DataFrame) -> float:
    return round(float(cat.loc[instance_type, "hourly_usd"]) * HOURS_PER_MONTH, 2)


def classify(stats: pd.DataFrame, cfg: dict) -> pd.Series:
    """FR4: idle / under-provisioned / over-provisioned / right-sized."""
    idle = (stats.avg_cpu < cfg["idle_avg"]) & (stats.peak_cpu < cfg["idle_peak"]) & (stats.days >= cfg["idle_days"])
    under = stats.pct_sat > cfg["under_pct"]
    over = (stats.avg_cpu < cfg["over_avg"]) & (stats.peak_mem < cfg["over_mem_peak"]) & (stats.days >= cfg["over_days"])
    out = pd.Series("right-sized", index=stats.index)
    out[over] = "over-provisioned"
    out[under] = "under-provisioned"
    out[idle] = "idle"
    return out


def _ladder(cat: pd.DataFrame) -> list:
    return list(cat.sort_values("size_rank").index)


def plan_s1(stats, cat, cfg) -> pd.DataFrame:
    """S1 threshold: idle/over-provisioned VMs move down ONE size, guarded by p99 utilisation after the change."""
    ladder = _ladder(cat)
    rows = []
    for r in stats[stats.classification.isin(["idle", "over-provisioned"])].itertuples():
        i = ladder.index(r.instance_type)
        if i == 0:
            continue
        new = ladder[i - 1]
        cr = cat.loc[r.instance_type, "vcpu"] / cat.loc[new, "vcpu"]
        mr = cat.loc[r.instance_type, "mem_gb"] / cat.loc[new, "mem_gb"]
        if r.p99_cpu * cr > cfg["s1_guard"] or r.p99_mem * mr > cfg["s1_guard"]:
            continue                                      # guard rule: never move down if p99 would exceed 85%
        rows.append((r.vm_id, r.instance_type, new, cr, mr,
                     monthly_cost(r.instance_type, cat) - monthly_cost(new, cat)))
    return pd.DataFrame(rows, columns=["vm_id", "current_type", "recommended", "cpu_ratio", "mem_ratio", "saving"])


def plan_s2(stats, cat, cfg) -> pd.DataFrame:
    """S2 percentile: smallest size covering p95 demand + 20% headroom (needs enough history)."""
    ladder = _ladder(cat)
    rows = []
    for r in stats[stats.days >= cfg["s2_days"]].itertuples():
        cur = cat.loc[r.instance_type]
        need_cpu = r.p95_cpu / 100 * cur.vcpu * cfg["s2_headroom"]
        need_mem = r.p95_mem / 100 * cur.mem_gb * cfg["s2_headroom"]
        new = next((t for t in ladder if cat.loc[t, "vcpu"] >= need_cpu and cat.loc[t, "mem_gb"] >= need_mem), ladder[-1])
        if cat.loc[new, "size_rank"] >= cur.size_rank:
            continue                                      # only down-sizes are "savings"
        rows.append((r.vm_id, r.instance_type, new, cur.vcpu / cat.loc[new, "vcpu"], cur.mem_gb / cat.loc[new, "mem_gb"],
                     monthly_cost(r.instance_type, cat) - monthly_cost(new, cat)))
    return pd.DataFrame(rows, columns=["vm_id", "current_type", "recommended", "cpu_ratio", "mem_ratio", "saving"])


def plan_s3(stats, cat, cfg) -> pd.DataFrame:
    """S3 schedule: dev/test VMs with no load at night/weekends are stopped in those hours. Production is never scheduled."""
    rows = []
    d = stats[(stats.env == "dev/test") & (stats.days >= 2)]
    for r in d.itertuples():
        if r.off_avg < cfg["s3_off_avg"] and r.off_peak < cfg["s3_off_peak"]:
            rows.append((r.vm_id, r.instance_type, "schedule-off", 1.0, 1.0,
                         round(monthly_cost(r.instance_type, cat) * cfg["s3_off_fraction"], 2), r.off_busy_pct))
    return pd.DataFrame(rows, columns=["vm_id", "current_type", "recommended", "cpu_ratio", "mem_ratio", "saving", "risk_pct"])
