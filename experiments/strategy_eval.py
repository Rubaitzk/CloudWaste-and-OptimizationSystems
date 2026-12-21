"""Evaluate S1, S2, S3 and combined strategies on the Assignment 1 40-VM fleet across multiple seeds.

Run:  python experiments/strategy_eval.py --seeds 1-10
Writes results/strategy_eval.csv and <DOCS_DIR>/RESULTS_STRATEGIES.md (mean +/- sd, all real simulated numbers).
"""
from __future__ import annotations

import argparse
import csv
import os
import random
import statistics
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "services" / "worker"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import analysis as A  # noqa: E402
from libs.simcore.model import demand  # noqa: E402
from libs.paths import DOCS_DIR  # noqa: E402
from libs.simcore.whatif import percentile, simulate_whatif  # noqa: E402

CATALOG = {
    "m5.large": {"vcpu": 2, "mem_gb": 8, "hourly_usd": 0.096, "size_rank": 1},
    "m5.xlarge": {"vcpu": 4, "mem_gb": 16, "hourly_usd": 0.192, "size_rank": 2},
    "m5.2xlarge": {"vcpu": 8, "mem_gb": 32, "hourly_usd": 0.384, "size_rank": 3},
    "m5.4xlarge": {"vcpu": 16, "mem_gb": 64, "hourly_usd": 0.768, "size_rank": 4},
}
MIX = [("m5.large", 2, 8, 16), ("m5.xlarge", 4, 16, 14), ("m5.2xlarge", 8, 32, 8), ("m5.4xlarge", 16, 64, 2)]
PROFILES = ["steady", "bursty", "diurnal", "idle"]
FIXED_NOW = datetime(2026, 12, 20, 12, 30, tzinfo=timezone.utc)


def _load_env():
    path = ROOT / ".env"
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


def assignment1_fleet(seed: int) -> list[dict]:
    rnd = random.Random(seed * 7919 + 17)
    fleet = []
    i = 0
    for name, vcpu, mem, count in MIX:
        for _ in range(count):
            prof = PROFILES[i % len(PROFILES)]
            i += 1
            fleet.append(dict(
                vm_id=f"vm-{seed}-{len(fleet):05d}", instance_type=name, vcpu=vcpu, mem=mem, profile=prof,
                need_cpu=vcpu * rnd.uniform(0.08, 0.60), need_mem=mem * rnd.uniform(0.15, 0.65),
                seed=seed, env="dev/test" if rnd.random() < 0.3 else "production",
                owner=f"team-{rnd.randint(1, 6)}", phase=rnd.uniform(0, 6.28),
            ))
    rnd.shuffle(fleet)
    return fleet


def _is_off(ts: datetime) -> bool:
    return ts.weekday() >= 5 or ts.hour < 8 or ts.hour >= 20


def _clean_observe(vm, timestamps):
    cpus, mems, off_cpus = [], [], []
    sat = 0
    for ts in timestamps:
        dcpu, dmem = demand(vm, ts)
        c = max(0.0, min(100.0, 100.0 * dcpu / vm["vcpu"]))
        m = max(1.0, min(100.0, 100.0 * dmem / vm["mem"]))
        cpus.append(round(c, 2)); mems.append(round(m, 2))
        sat += int(dcpu > vm["vcpu"] or dmem > vm["mem"])
        if _is_off(ts):
            off_cpus.append(c)
    return cpus, mems, off_cpus, sat


def build_stats(fleet: list[dict], timestamps: list[datetime]):
    import pandas as pd
    rows = []
    for vm in fleet:
        cpus, mems, off_cpus, sat = _clean_observe(vm, timestamps)
        n = len(timestamps)
        rows.append(dict(
            vm_id=vm["vm_id"], instance_type=vm["instance_type"], env=vm["env"], n=n,
            days=(timestamps[-1] - timestamps[0]).total_seconds() / 86400.0 if n > 1 else 0.0,
            avg_cpu=statistics.fmean(cpus), p95_cpu=percentile(cpus, 0.95), p99_cpu=percentile(cpus, 0.99), peak_cpu=max(cpus),
            avg_mem=statistics.fmean(mems), p95_mem=percentile(mems, 0.95), p99_mem=percentile(mems, 0.99), peak_mem=max(mems),
            pct_sat=100.0 * sat / n, off_avg=statistics.fmean(off_cpus) if off_cpus else 0.0,
            off_peak=max(off_cpus) if off_cpus else 0.0,
            off_busy_pct=100.0 * sum(c >= 10 for c in off_cpus) / len(off_cpus) if off_cpus else 0.0,
        ))
    cat = pd.DataFrame(CATALOG).T.astype(float)
    return pd.DataFrame(rows), cat


def rejections(stats, cat, cfg, strategy: str) -> int:
    if strategy in ("S1", "S1+S3"):
        ladder = list(cat.sort_values("size_rank").index)
        n = 0
        for r in stats[stats.classification.isin(["idle", "over-provisioned"])].itertuples():
            i = ladder.index(r.instance_type)
            if i == 0:
                continue
            new = ladder[i - 1]
            cr = cat.loc[r.instance_type, "vcpu"] / cat.loc[new, "vcpu"]
            mr = cat.loc[r.instance_type, "mem_gb"] / cat.loc[new, "mem_gb"]
            if r.p99_cpu * cr > cfg["s1_guard"] or r.p99_mem * mr > cfg["s1_guard"]:
                n += 1
        return n
    if strategy == "S2":
        return int((stats.days < cfg["s2_days"]).sum())
    if strategy == "S3":
        cand = stats[(stats.env == "production") & (stats.days >= 2)]
        return int(((cand.off_avg < cfg["s3_off_avg"]) & (cand.off_peak < cfg["s3_off_peak"])).sum())
    return 0


def evaluate_seed(seed: int, timestamps: list[datetime], cfg: dict, eval_timestamps: list[datetime] | None = None) -> list[dict]:
    """Plan on `timestamps`; measure the what-if on `eval_timestamps` (defaults to the same window = in-sample)."""
    eval_timestamps = eval_timestamps or timestamps
    fleet = assignment1_fleet(seed)
    stats, cat = build_stats(fleet, timestamps)
    stats["classification"] = A.classify(stats, cfg)
    models = [dict(vm) for vm in fleet]
    p1, p2, p3 = A.plan_s1(stats, cat, cfg), A.plan_s2(stats, cat, cfg), A.plan_s3(stats, cat, cfg)

    plans = {
        "S1": (dict(zip(p1.vm_id, p1.recommended)) if len(p1) else {}, set()),
        "S2": (dict(zip(p2.vm_id, p2.recommended)) if len(p2) else {}, set()),
        "S3": ({}, set(p3.vm_id) if len(p3) else set()),
    }
    s1_map = dict(zip(p1.vm_id, p1.recommended)) if len(p1) else {}
    s2_map = dict(zip(p2.vm_id, p2.recommended)) if len(p2) else {}
    s3_set = set(p3.vm_id) if len(p3) else set()
    plans["S1+S3"] = (s1_map, s3_set)
    plans["S2+S3"] = (s2_map, s3_set)

    out = []
    for strategy, (new_types, scheduled) in plans.items():
        res = simulate_whatif(models, eval_timestamps, CATALOG, new_types=new_types, scheduled_off=scheduled, tz_name="UTC")
        before = res["cost_before"]
        after = res["cost_after"]
        saving = before - after
        out.append({
            "seed": seed, "strategy": strategy, "vms": len(stats), "cost_before": round(before, 2),
            "cost_after": round(after, 2), "saving_usd": round(saving, 2),
            "saving_pct": round(100.0 * saving / before, 2) if before else 0.0,
            "risk_pct": res["perf_risk_after_pct"], "saturation_pct": res["saturated_after_pct"],
            "avg_cpu_before": res["avg_cpu_before"], "avg_cpu_after": res["avg_cpu_after"],
            "p95_cpu_before": res["p95_cpu_before"], "p95_cpu_after": res["p95_cpu_after"],
            "vms_changed": res["vms_changed"], "guard_rejections": rejections(stats, cat, cfg, strategy),
        })
    return out


def parse_seeds(text: str) -> list[int]:
    if "-" in text and "," not in text:
        a, b = text.split("-", 1)
        return list(range(int(a), int(b) + 1))
    return [int(x) for x in text.split(",") if x.strip()]


def write_markdown(rows: list[dict], path: Path, cfg: dict, seed_spec: str):
    import pandas as pd
    df = pd.DataFrame(rows)
    lines = [
        "# Strategy evaluation results (Stage 2)", "",
        f"Command: `python experiments/strategy_eval.py --seeds {seed_spec}{' --holdout' if cfg.get('_holdout') else ''}`", "",
        ("Window: plans built on days 1-14, what-if measured on the following 14 days (out-of-sample)." if cfg.get("_holdout")
         else "Window: plans built and measured on the same 14 days (in-sample)."), "",
        "Assignment 1 40-VM fleet (16 m5.large, 14 m5.xlarge, 8 m5.2xlarge, 2 m5.4xlarge; four workload profiles), "
        "14 days at 5-minute samples, deterministic simcore demand model. Values are mean +/- sample sd across seeds; "
        "risk = share of samples above 85% utilisation after the change (S3 = dev/test off-hours busy risk), "
        "saturation = demand > capacity.", "",
        "| Strategy | Saving $/month | Saving % | Risk % | Saturation % | Avg CPU before -> after | P95 CPU before -> after | VMs changed | Guard rejections |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    order = ["S1", "S2", "S3", "S1+S3", "S2+S3"]
    for strategy in order:
        g = df[df.strategy == strategy]
        if g.empty:
            continue
        def ms(col):
            vals = g[col].astype(float).tolist()
            mean = statistics.fmean(vals)
            sd = statistics.stdev(vals) if len(vals) > 1 else 0.0
            return f"{mean:.2f} +/- {sd:.2f}"
        lines.append(
            f"| {strategy} | {ms('saving_usd')} | {ms('saving_pct')} | {ms('risk_pct')} | {ms('saturation_pct')} | "
            f"{ms('avg_cpu_before')} -> {ms('avg_cpu_after')} | {ms('p95_cpu_before')} -> {ms('p95_cpu_after')} | "
            f"{ms('vms_changed')} | {ms('guard_rejections')} |"
        )
    lines += [
        "", f"Thresholds used: idle avg_cpu < {cfg['idle_avg']}%, peak_cpu < {cfg['idle_peak']}%, >= {cfg['idle_days']} days; "
        f"over avg_cpu < {cfg['over_avg']}%, peak_mem < {cfg['over_mem_peak']}%, >= {cfg['over_days']} days; "
        f"under pct_sat > {cfg['under_pct']}%; S1 guard p99 <= {cfg['s1_guard']}%; S2 headroom {cfg['s2_headroom']}x; "
        f"S3 off avg < {cfg['s3_off_avg']}%, peak < {cfg['s3_off_peak']}%, dev/test only.", "",
        "## Tuning log", "",
    ]
    ok = {
        s: bool((g["risk_pct"] <= 2.0).all() and (g["saving_pct"] >= 20.0).all())
        for s, g in df.groupby("strategy")
    }
    lines.append("Goal check per strategy (>=20% saving and <=2% risk on every seed): " +
                 ", ".join(f"{k}={'PASS' if v else 'FAIL'}" for k, v in ok.items()))
    lines.append("No threshold retuning was applied unless noted in the Stage 2 STATUS entry." if not cfg.get("_tuned") else
                 "Threshold tuning log: " + str(cfg.get("_tuning_log")))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    _load_env()
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", default="1-10")
    ap.add_argument("--days", type=int, default=14)
    ap.add_argument("--step-min", type=int, default=5)
    ap.add_argument("--out", default=str(ROOT / "results" / "strategy_eval.csv"))
    ap.add_argument("--markdown", default=str(DOCS_DIR / "RESULTS_STRATEGIES.md"))
    ap.add_argument("--no-markdown", action="store_true")
    ap.add_argument("--holdout", action="store_true",
                    help="measure the what-if on the NEXT --days window (out-of-sample) instead of the planning window")
    a = ap.parse_args()
    seeds = parse_seeds(a.seeds)
    steps = int(a.days * 24 * 60 / a.step_min)
    timestamps = [FIXED_NOW - timedelta(minutes=a.step_min * i) for i in range(steps, -1, -1)]
    eval_ts = [t + timedelta(days=a.days) for t in timestamps] if a.holdout else None
    cfg = A.default_cfg()
    all_rows = []
    for seed in seeds:
        rows = evaluate_seed(seed, timestamps, cfg, eval_ts)
        for r in rows:
            r["window"] = "holdout" if a.holdout else "in-sample"
        all_rows.extend(rows)
        best = ", ".join(f"{r['strategy']}: {r['saving_pct']}%/${r['saving_usd']} risk {r['risk_pct']}%" for r in rows)
        print(f"seed {seed}: {best}", flush=True)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(all_rows[0]))
        w.writeheader(); w.writerows(all_rows)
    if not a.no_markdown:
        md = Path(a.markdown)
        md.parent.mkdir(parents=True, exist_ok=True)
        cfg["_holdout"] = a.holdout
        write_markdown(all_rows, md, cfg, a.seeds)
    print(f"wrote {out}")
    if not a.no_markdown:
        print(f"wrote {a.markdown}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
