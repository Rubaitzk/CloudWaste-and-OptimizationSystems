"""Recompute the elasticity metrics exactly as defined in Assignment 2 Table 12 for every run, from saved timeseries.

    python experiments/table12_metrics.py

- Under-provisioned time = share of sample intervals where demand exceeds supply: ingest p95 above the 500 ms target
  (Table 3) or queue wait above 5 minutes. Queue wait is estimated per sample as waiting jobs x mean job duration /
  running workers, in real seconds: time compression speeds up job *arrivals* (60x the design rate), not job
  *processing*, so the wait a customer would see is the wall-clock wait - compared directly with 300 s.
- Over-provisioning ratio = node-hours supplied / node-hours needed. Nodes follow the design's memory rule
  (Appendix B: containers' memory / 6.8 GB per m5.large, minimum 2); "needed" containers are the fewest workers that keep
  the estimated queue wait within 5 minutes and the fewest api replicas that keep api CPU <= 60 % of its limit
  (policy minimums api 2, worker 1).
Writes the values into each run's *_summary.json (keys over_provisioning_ratio / under_provisioned_time_pct; the
earlier replica-threshold values are kept as *_replica_rule) and rebuilds results/summary.csv. Output: results/table12_metrics.csv
"""
from __future__ import annotations

import csv
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "experiments"))
from ramp import rebuild_summary  # noqa: E402

MEM_GB = {"api": 0.5, "worker": 2.0, "dashboard": 2.0}
P95_TARGET_MS, WAIT_TARGET_S = 500.0, 300.0


def nodes(api: float, worker: float, dash: float) -> float:
    return max(2.0, (api * MEM_GB["api"] + worker * MEM_GB["worker"] + dash * MEM_GB["dashboard"]) / 6.8)


def evaluate(ts_rows: list[dict], job_avg_ms: float, tick_s: float) -> dict:
    scale = 1.0                                              # wait is real time (see docstring); tick_s kept for the record
    job_s = max(job_avg_ms, 1.0) / 1000.0
    under = supplied = needed = 0.0
    for r in ts_rows:
        api, worker, dash = int(r["api"]), int(r["worker"]), int(r["dashboard"] or 1)
        q = int(r["queue_length"] or 0)
        wait_design_s = q * job_s / max(worker, 1) * scale
        p95 = float(r["ingest_p95_ms"]) if r.get("ingest_p95_ms") not in ("", None) else 0.0
        under += p95 > P95_TARGET_MS or wait_design_s > WAIT_TARGET_S
        need_worker = max(1, math.ceil(q * job_s * scale / WAIT_TARGET_S)) if q else 1
        api_cores = float(r.get("cpu_cores_api") or 0)
        need_api = max(2, math.ceil(api_cores / (0.5 * 0.6)))
        supplied += nodes(api, worker, dash)
        needed += nodes(need_api, need_worker, dash)
    n = max(1, len(ts_rows))
    return {"under_provisioned_time_pct": round(100 * under / n, 1), "over_provisioning_ratio": round(supplied / needed, 2)}


def main() -> int:
    out_rows = []
    for f in sorted((ROOT / "results").glob("*_summary.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        ts = ROOT / "results" / d.get("timeseries", "")
        if not d.get("timeseries") or not ts.exists() or "job_avg_ms" not in d:
            continue
        rows = list(csv.DictReader(open(ts, newline="", encoding="utf-8")))
        if d.get("measure") == "main":                       # same window as the scenario metrics
            main_phase = max(d["phases"].split(","), key=lambda p: ["idle", "low", "normal", "peak"].index(p.split(":")[0])).split(":")[0]
            first = [r for r in rows if r["phase"] == main_phase]
            rows = first
        m = evaluate(rows, float(d["job_avg_ms"]), float(d["tick_seconds"]))
        if "over_provisioning_ratio_replica_rule" not in d:
            d["over_provisioning_ratio_replica_rule"] = d.get("over_provisioning_ratio")
            d["under_provisioned_time_pct_replica_rule"] = d.get("under_provisioned_time_pct")
        d.update(m)
        d["table12_definitions"] = "Assignment 2 Table 12 (p95 > 500 ms or queue wait > 5 min; node-hours by memory rule)"
        f.write_text(json.dumps(d, indent=2), encoding="utf-8")
        out_rows.append({"label": d["label"], "generated_at": d["generated_at"], **m,
                         "over_provisioning_ratio_replica_rule": d["over_provisioning_ratio_replica_rule"],
                         "under_provisioned_time_pct_replica_rule": d["under_provisioned_time_pct_replica_rule"]})
    rebuild_summary(ROOT / "results")
    out = ROOT / "results" / "table12_metrics.csv"
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(out_rows[0]))
        w.writeheader()
        w.writerows(out_rows)
    for r in out_rows:
        print(r)
    print(f"wrote {out} and rebuilt results/summary.csv")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
