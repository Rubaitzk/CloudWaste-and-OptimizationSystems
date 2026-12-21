"""Fallback Docker Desktop metrics exporter: republishes `docker stats` as Prometheus gauges.

cAdvisor on Docker Desktop's containerd snapshotter can scrape the host but does not discover workload containers
(overlayfs layer errors). Run this on the host alongside `docker compose --profile monitoring up -d`:
    python infra/monitoring/docker_stats_exporter.py --port 9101 --interval 4
Prometheus scrapes it via host.docker.internal:9101.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import time

from prometheus_client import Gauge, start_http_server

PROJECT = os.getenv("COMPOSE_PROJECT_NAME", "cloudwaste")
CPU_PCT = Gauge("cloudwaste_container_cpu_percent", "Container CPU percent (docker stats CPUPerc)", ["name", "service"])
CPU_CORES = Gauge("cloudwaste_container_cpu_cores", "Container CPU cores used (CPUPerc/100)", ["name", "service"])
MEM_BYTES = Gauge("cloudwaste_container_memory_bytes", "Container memory working set bytes", ["name", "service"])
MEM_LIMIT = Gauge("cloudwaste_container_memory_limit_bytes", "Container memory limit bytes", ["name", "service"])
MEM_PCT = Gauge("cloudwaste_container_memory_percent", "Container memory percent of limit", ["name", "service"])
NET_RX = Gauge("cloudwaste_container_network_rx_bytes_total", "Container cumulative network received bytes", ["name", "service"])
NET_TX = Gauge("cloudwaste_container_network_tx_bytes_total", "Container cumulative network transmitted bytes", ["name", "service"])
CONTAINER_COUNT = Gauge("cloudwaste_container_count", "Running CloudWaste containers by service", ["service"])

_UNITS = {"b": 1, "kb": 1000, "mb": 1000 ** 2, "gb": 1000 ** 3, "tb": 1000 ** 4,
          "kib": 1024, "mib": 1024 ** 2, "gib": 1024 ** 3, "tib": 1024 ** 4}
_NUM = re.compile(r"^\s*([0-9.]+)\s*([a-zA-Z]*)\s*$")


def parse_bytes(text: str) -> float:
    m = _NUM.match(text or "")
    if not m:
        return 0.0
    return float(m.group(1)) * _UNITS.get(m.group(2).lower(), 1)


def parse_pair(text: str) -> tuple[float, float]:
    parts = (text or "0B / 0B").split("/")
    first = parse_bytes(parts[0])
    second = parse_bytes(parts[1]) if len(parts) > 1 else 0.0
    return first, second


def service_of(name: str) -> str:
    prefix = PROJECT + "-"
    rest = name[len(prefix):] if name.startswith(prefix) else name
    return rest.rsplit("-", 1)[0] if "-" in rest else rest


def collect():
    out = subprocess.run(["docker", "stats", "--no-stream", "--format", "{{json .}}"],
                         capture_output=True, text=True, timeout=30).stdout
    rows = []
    for line in out.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            d = json.loads(line)
        except ValueError:
            continue
        name = d.get("Name", "")
        if not name.startswith(PROJECT + "-"):
            continue
        rows.append(d)
    active = set()
    counts = {}
    for d in rows:
        name = d["Name"]
        svc = service_of(name)
        active.add((name, svc))
        counts[svc] = counts.get(svc, 0) + 1
        cpu = float(str(d.get("CPUPerc", "0%")).strip().rstrip("%") or 0)
        mem, limit = parse_pair(d.get("MemUsage", "0B / 0B"))
        mem_pct = float(str(d.get("MemPerc", "0%")).strip().rstrip("%") or 0)
        rx, tx = parse_pair(d.get("NetIO", "0B / 0B"))
        CPU_PCT.labels(name, svc).set(cpu)
        CPU_CORES.labels(name, svc).set(cpu / 100.0)
        MEM_BYTES.labels(name, svc).set(mem)
        MEM_LIMIT.labels(name, svc).set(limit)
        MEM_PCT.labels(name, svc).set(mem_pct)
        NET_RX.labels(name, svc).set(rx)
        NET_TX.labels(name, svc).set(tx)
    # remove stale container labels
    for metric in (CPU_PCT, CPU_CORES, MEM_BYTES, MEM_LIMIT, MEM_PCT, NET_RX, NET_TX):
        for labels in list(metric._metrics):
            if labels not in active:
                metric.remove(*labels)
    for svc in list(CONTAINER_COUNT._metrics):
        if svc not in counts:
            CONTAINER_COUNT.remove(svc)
    for svc, n in counts.items():
        CONTAINER_COUNT.labels(svc).set(n)
    return len(rows)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=9101)
    ap.add_argument("--interval", type=float, default=4.0)
    a = ap.parse_args()
    start_http_server(a.port)
    print(f"docker-stats exporter on :{a.port} (project={PROJECT}, interval={a.interval}s)", flush=True)
    last = None
    while True:
        try:
            n = collect()
            if n != last:                         # log only when the container count changes (keeps the log quiet)
                print(f"collected {n} containers", flush=True)
                last = n
        except Exception as e:
            print(f"collect failed: {e}", flush=True)
        time.sleep(a.interval)


if __name__ == "__main__":
    raise SystemExit(main())
