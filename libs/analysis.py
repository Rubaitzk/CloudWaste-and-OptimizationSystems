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


# ---------------------------------------------------------------------------------------------------------------
# Savings sandbox (web app): fast re-planning from stored per-VM statistics, with risk estimated from percentiles.
# QUANTILES are the probabilities at which vm_stats stores cpu_q / mem_q (0, 5, ..., 100 %).
QUANTILES = [i / 20 for i in range(21)]
SANDBOX_KEYS = ("idle_avg", "idle_peak", "over_avg", "over_mem_peak", "under_pct", "s1_guard", "s2_headroom",
                "s3_off_avg", "s3_off_peak")


def exceed_share(qs, threshold: float) -> float:
    """Share (0..1) of samples above `threshold`, read from a stored quantile curve by linear interpolation."""
    qs = [float(x) for x in qs]
    if not qs or threshold >= qs[-1]:
        return 0.0
    if threshold < qs[0]:
        return 1.0
    for i in range(1, len(qs)):
        if qs[i] >= threshold:
            lo, hi = qs[i - 1], qs[i]
            frac = (threshold - lo) / (hi - lo) if hi > lo else 1.0
            p = QUANTILES[i - 1] + frac * (QUANTILES[i] - QUANTILES[i - 1])
            return max(0.0, 1.0 - p)
    return 0.0


def sandbox_cfg(overrides: dict | None) -> dict:
    cfg = default_cfg()
    for k, v in (overrides or {}).items():
        if k in SANDBOX_KEYS and v is not None:
            cfg[k] = float(v)
    return cfg


def plan_custom(stats: pd.DataFrame, cat: pd.DataFrame, cfg: dict, sizing: str = "S2", schedule: bool = True,
                envs: list[str] | None = None, exclude: list[str] | None = None) -> pd.DataFrame:
    """One combined plan: a sizing strategy (S1, S2 or none) plus optional S3 schedule, restricted to envs/excluded VMs.

    Returns one row per VM with current/new size, scheduled flag, cost before/after, estimated risk after (% of the VM's
    samples above 85 % utilisation after the change; scheduled VMs: share of off-hours samples that were busy).
    """
    exclude = set(exclude or [])
    st = stats.copy()
    st["classification"] = classify(st, cfg)
    eligible = st[~st.vm_id.isin(exclude)]
    if envs:
        eligible = eligible[eligible.env.isin(envs)]
    sized = pd.DataFrame(columns=["vm_id", "recommended", "cpu_ratio", "mem_ratio"])
    if sizing == "S1":
        sized = plan_s1(eligible, cat, cfg)
    elif sizing == "S2":
        sized = plan_s2(eligible, cat, cfg)
    sched = set(plan_s3(eligible, cat, cfg).vm_id) if schedule else set()
    new_type = dict(zip(sized.vm_id, sized.recommended))
    ratios = {r.vm_id: (float(r.cpu_ratio), float(r.mem_ratio)) for r in sized.itertuples()}
    on_fraction = 1.0 - cfg["s3_off_fraction"]
    rows = []
    for r in st.itertuples():
        cur = r.instance_type
        new = new_type.get(r.vm_id, cur)
        before = float(cat.loc[cur, "hourly_usd"]) * HOURS_PER_MONTH
        after = float(cat.loc[new, "hourly_usd"]) * HOURS_PER_MONTH
        is_sched = r.vm_id in sched
        if is_sched:
            after *= on_fraction
        if r.vm_id in ratios:
            cr, mr = ratios[r.vm_id]
            risk = 100.0 * max(exceed_share(r.cpu_q, 85.0 / cr), exceed_share(r.mem_q, 85.0 / mr))
        else:
            risk = float(r.pct_sat)
        if is_sched:
            risk = max(risk, float(r.off_busy_pct) if r.vm_id not in ratios else risk)
        rows.append((r.vm_id, cur, new, is_sched, r.env, r.classification, round(before, 2), round(after, 2),
                     round(risk, 3), new != cur or is_sched, r.vm_id in exclude))
    return pd.DataFrame(rows, columns=["vm_id", "current_type", "new_type", "scheduled", "env", "classification",
                                       "cost_before", "cost_after", "risk_pct", "changed", "excluded"])


def summarize_plan(plan: pd.DataFrame) -> dict:
    before, after = float(plan.cost_before.sum()), float(plan.cost_after.sum())
    return {"cost_before": round(before, 2), "cost_after": round(after, 2), "saving": round(before - after, 2),
            "saving_pct": round(100 * (before - after) / before, 2) if before else 0.0,
            "risk_pct": round(float(plan.risk_pct.mean()), 3) if len(plan) else 0.0,
            "vms_changed": int(plan.changed.sum()), "vms_scheduled": int(plan.scheduled.sum()), "vms": int(len(plan))}


def frontier(stats: pd.DataFrame, cat: pd.DataFrame, cfg: dict, sizing: str, schedule: bool, envs, exclude,
             headrooms=(1.0, 1.05, 1.1, 1.15, 1.2, 1.3, 1.4, 1.5, 1.75, 2.0)) -> list[dict]:
    """Saving-vs-risk curve: the same plan re-run across S2 headrooms (or S1 guards) to show the trade-off."""
    out = []
    if sizing == "S1":
        for guard in (60, 65, 70, 75, 80, 85, 90, 95):
            s = summarize_plan(plan_custom(stats, cat, {**cfg, "s1_guard": guard}, "S1", schedule, envs, exclude))
            out.append({"param": "s1_guard", "value": guard, "saving_pct": s["saving_pct"], "risk_pct": s["risk_pct"]})
    else:
        for h in headrooms:
            s = summarize_plan(plan_custom(stats, cat, {**cfg, "s2_headroom": h}, "S2", schedule, envs, exclude))
            out.append({"param": "s2_headroom", "value": h, "saving_pct": s["saving_pct"], "risk_pct": s["risk_pct"]})
    return out
