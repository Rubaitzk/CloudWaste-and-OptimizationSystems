"""Table 3 "saving versus static sizing": elastic node-hours against a static Peak layout over one compressed weekday.

Two comparisons, both fixed before the run was made, and both reported:
  run_peak     a static layout that holds, all day, the largest task counts the autoscaled run itself reached
  design_peak  the static Peak layout of Assignment 2 (Appendix B: the Peak scenario needs up to 9 nodes)
Nodes follow the design's memory rule (host/autoscaler/nodes.py); there are no real nodes on one laptop.

    python experiments/weekday_saving.py            # newest results/weekday_*_timeseries.csv
"""
from __future__ import annotations

import csv
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from host.autoscaler.nodes import nodes_needed  # noqa: E402

DESIGN_PEAK_NODES = 9


def main() -> None:
    path = sorted((ROOT / "results").glob("weekday_*_timeseries.csv"))[-1]
    rows = list(csv.DictReader(open(path, newline="", encoding="utf-8")))
    tasks = ("api", "worker", "dashboard")
    elastic = [nodes_needed(*(int(r[k]) for k in tasks)) for r in rows]
    peak = {k: max(int(r[k]) for r in rows) for k in tasks}
    mean_nodes = statistics.mean(elastic)
    static = {"run_peak": nodes_needed(*(peak[k] for k in tasks)), "design_peak": DESIGN_PEAK_NODES}
    result = {"timeseries": path.name, "samples": len(rows), "elastic_nodes_mean": round(mean_nodes, 2),
              "elastic_nodes_min": min(elastic), "elastic_nodes_max": max(elastic), "peak_tasks": peak,
              "static_nodes": static,
              "saving_pct": {k: round(100 * (1 - mean_nodes / v), 1) for k, v in static.items()},
              "under_provisioned_samples_pct": round(100 * statistics.mean(
                  int(r["api"]) < int(r["needed_api"]) or int(r["worker"]) < int(r["needed_worker"]) for r in rows), 1)}
    out = ROOT / "results" / path.name.replace("_timeseries.csv", "_saving.json")
    out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
