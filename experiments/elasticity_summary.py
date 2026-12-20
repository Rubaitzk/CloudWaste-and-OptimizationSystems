"""Analyse one elasticity ramp (Stage 7 item 4) -> results/elasticity_<ts>.json

    python experiments/elasticity_summary.py [--ramp results/ramp_<ts>_timeseries.csv]

From the ramp timeseries, results/scaling_events.csv (rows inside the ramp window) and the probe CSV of the same run:
scale-out time (threshold breach -> decision -> new replica serving), failed probes during scale-in windows
(scale_in decision .. +30 s), under-provisioned time share, over-provisioning ratio, container utilisation band,
and compute cost of the autoscaled run vs a static layout fixed at the run's maximum replicas ("static Peak").
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MEM_LIMIT_GB = {"api": 0.5, "worker": 2.0, "dashboard": 2.0}     # keep in sync with docker-compose.yml
NODE_MEM_GB, NODE_USD_H = 6.8, 0.096


def rd(p: Path) -> list[dict]:
    return list(csv.DictReader(open(p, newline="", encoding="utf-8")))


def nodes(api: float, worker: float, dash: float) -> int:
    return max(2, math.ceil((api * MEM_LIMIT_GB["api"] + worker * MEM_LIMIT_GB["worker"] + dash * MEM_LIMIT_GB["dashboard"]) / NODE_MEM_GB))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ramp")
    a = ap.parse_args()
    ramp = Path(a.ramp) if a.ramp else sorted((ROOT / "results").glob("ramp_*_timeseries.csv"))[-1]
    stamp = ramp.name.split("_")[1]
    rows = rd(ramp)
    t0 = datetime.fromisoformat(rows[0]["utc"]) - timedelta(seconds=10)
    t1 = datetime.fromisoformat(rows[-1]["utc"]) + timedelta(seconds=60)
    ev = [e for e in rd(ROOT / "results" / "scaling_events.csv")
          if e["timestamp"] and t0 <= datetime.fromisoformat(e["timestamp"]) <= t1]
    outs = [e for e in ev if e["event"] == "scale_out"]
    serving = [e for e in ev if e["event"] == "serving"]
    ins = [e for e in ev if e["event"] == "scale_in"]
    so = []
    for e in serving:
        b2d, d2s = float(e["seconds_breach_to_decision"] or 0), float(e["seconds_to_serving"])
        so.append({"service": e["service"], "breach_to_decision_s": b2d, "decision_to_serving_s": d2s, "breach_to_serving_s": round(b2d + d2s, 2)})
    probe = ROOT / "results" / f"probe_ramp_{stamp}.csv"
    failed_in = failed_total = probes = None
    if probe.exists():
        pr = rd(probe)
        day = t0.astimezone().date()
        def ts(r):                                  # probe writes local wall-clock HH:MM:SS
            return datetime.combine(day, datetime.strptime(r["time"], "%H:%M:%S").time()).astimezone(timezone.utc)
        probes = len(pr)
        failed_total = sum(r["status"] != "200" for r in pr)
        windows = [(datetime.fromisoformat(e["timestamp"]), datetime.fromisoformat(e["timestamp"]) + timedelta(seconds=30)) for e in ins]
        failed_in = sum(1 for r in pr if r["status"] != "200" and any(w0 <= ts(r) <= w1 for w0, w1 in windows))
    under = [r for r in rows if int(r["api"]) < int(r["needed_api"]) or int(r["worker"]) < int(r["needed_worker"])]
    prov = [int(r["api"]) + int(r["worker"]) for r in rows]
    need = [int(r["needed_api"]) + int(r["needed_worker"]) for r in rows]
    dt = statistics.mean(float(b["t_s"]) - float(a_["t_s"]) for a_, b in zip(rows, rows[1:]))
    auto_cost = sum(nodes(int(r["api"]), int(r["worker"]), int(r["dashboard"])) * NODE_USD_H * dt / 3600 for r in rows)
    mx = {k: max(int(r[k]) for r in rows) for k in ("api", "worker", "dashboard")}
    static_cost = nodes(mx["api"], mx["worker"], mx["dashboard"]) * NODE_USD_H * dt * len(rows) / 3600
    # container-level utilisation band: worker CPU cores used / worker cores provisioned (0.5 each), while load > 0
    util = [float(r["cpu_cores_worker"]) / (0.5 * int(r["worker"])) * 100 for r in rows if r["phase"] != "idle" and int(r["worker"])]
    res = {
        "ramp": ramp.name, "samples": len(rows), "sample_interval_s": round(dt, 1),
        "scale_out_events": len(outs), "scale_in_events": len(ins), "scale_out_times": so,
        "worker_breach_to_serving_s_median": statistics.median([x["breach_to_serving_s"] for x in so if x["service"] == "worker"]) if any(x["service"] == "worker" for x in so) else None,
        "api_breach_to_serving_s_median": statistics.median([x["breach_to_serving_s"] for x in so if x["service"] == "api"]) if any(x["service"] == "api" for x in so) else None,
        "probe_requests": probes, "probe_failed_total": failed_total, "probe_failed_during_scale_in": failed_in,
        "under_provisioned_time_pct": round(100 * len(under) / len(rows), 1),
        "over_provisioning_ratio": round(statistics.mean(prov) / statistics.mean(need), 2),
        "worker_cpu_util_pct_of_provisioned": {"p10": round(sorted(util)[len(util) // 10], 1), "median": round(statistics.median(util), 1),
                                               "p90": round(sorted(util)[int(len(util) * 0.9)], 1)} if util else None,
        "max_replicas": mx, "compute_cost_autoscaled_usd": round(auto_cost, 4),
        "compute_cost_static_peak_layout_usd": round(static_cost, 4),
        "saving_vs_static_peak_pct": round(100 * (1 - auto_cost / static_cost), 1) if static_cost else None,
        "note": "costs: EC2 m5.large equivalents from the memory rule (min 2 nodes), only for the ramp's duration",
    }
    out = ROOT / "results" / f"elasticity_{stamp}.json"
    out.write_text(json.dumps(res, indent=2), encoding="utf-8")
    print(json.dumps(res, indent=2))
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
