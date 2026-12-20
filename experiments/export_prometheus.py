"""Export key Prometheus series over a time window to CSV via the Prometheus HTTP API.

Usage:  python experiments/export_prometheus.py --seconds 300 --out results/prometheus_export.csv
"""
from __future__ import annotations

import argparse
import csv
import time
from datetime import datetime
from pathlib import Path

import requests

QUERIES = {
    "api_requests_per_s": "sum(rate(cloudwaste_api_requests_total[1m]))",
    "ingest_samples_per_s": "sum(rate(cloudwaste_ingest_samples_total[1m]))",
    "ingest_p95_s": 'histogram_quantile(0.95, sum by (le) (rate(cloudwaste_api_request_duration_seconds_bucket{route="/v1/ingest"}[2m])))',
    "queue_jobs": "max(cloudwaste_queue_jobs)",
    "queue_processing": "max(cloudwaste_queue_processing)",
    "queue_dead": "max(cloudwaste_queue_dead)",
    "worker_job_p95_s": "histogram_quantile(0.95, sum by (le) (rate(cloudwaste_worker_job_duration_seconds_bucket[2m])))",
    "api_replicas": 'count(up{job="cloudwaste-api"})',
    "worker_replicas": 'count(up{job="cloudwaste-worker"})',
    "container_cpu_cores": "sum by (service) (cloudwaste_container_cpu_cores)",
    "container_memory_bytes": "sum by (service) (cloudwaste_container_memory_bytes)",
    "container_count": "sum by (service) (cloudwaste_container_count)",
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:9090")
    ap.add_argument("--seconds", type=int, default=300)
    ap.add_argument("--start", help="ISO UTC start (with --end) instead of the last --seconds")
    ap.add_argument("--end", help="ISO UTC end")
    ap.add_argument("--step", type=int, default=15)
    ap.add_argument("--out", default="results/prometheus_export.csv")
    a = ap.parse_args()
    end = datetime.fromisoformat(a.end).timestamp() if a.end else time.time()
    start = datetime.fromisoformat(a.start).timestamp() if a.start else end - a.seconds
    rows = []
    for name, expr in QUERIES.items():
        try:
            r = requests.get(
                f"{a.url}/api/v1/query_range",
                params={"query": expr, "start": start, "end": end, "step": a.step}, timeout=20,
            )
            r.raise_for_status()
            data = r.json()
        except Exception as e:
            print(f"WARN {name}: Prometheus query failed: {e}")
            continue
        if data.get("status") != "success":
            print(f"WARN {name}: {data.get('error')}")
            continue
        for series in data["data"]["result"]:
            metric = series.get("metric", {})
            label = ";".join(f"{k}={v}" for k, v in sorted(metric.items()) if k != "__name__")
            for ts, val in series["values"]:
                rows.append({"timestamp": ts, "metric": name, "labels": label, "value": val})
        print(f"{name}: {len(data['data']['result'])} series")
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["timestamp", "metric", "labels", "value"])
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {out} ({len(rows)} rows)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
