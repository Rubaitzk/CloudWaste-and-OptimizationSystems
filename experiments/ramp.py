"""Elasticity ramp (Stages 6/7): low -> normal -> peak -> normal -> low in one continuous run.

    python experiments/ramp.py --phases low:90,normal:120,peak:180,normal:120,low:240 --tick-seconds 5

Each phase activates a number of tenants (collectors posting one batch per tick for their VMs) and simulated
dashboard users (GET summary/findings every 3-6 s, sometimes POST a what-if). Run the autoscaler separately
(`python host/autoscaler/autoscaler.py --experiment`) or keep a fixed layout for a static baseline.
Every --sample-seconds it records: phase, replicas per service, api CPU % of limit, queue length, ingest latency
p50/p95 of the window, requests, errors, estimated cost-rate. Outputs (all in results/):
    ramp_<ts>_timeseries.csv, ramp_<ts>_summary.json   (+ probe_ramp_<ts>.csv when --probe)
Time compression: one 5-minute collector tick = --tick-seconds real seconds (default 5 s = 60x).
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import random
import statistics
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import redis
import requests

ROOT = Path(__file__).resolve().parents[1]
for _line in (ROOT / ".env").read_text(encoding="utf-8").splitlines() if (ROOT / ".env").exists() else []:
    _line = _line.strip()
    if _line and not _line.startswith("#") and "=" in _line:
        _k, _v = _line.split("=", 1)
        os.environ.setdefault(_k.strip(), _v.strip())
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "economics"))

import cost_model as cm  # noqa: E402
from libs import simcore  # noqa: E402

API = os.getenv("API_URL", f"http://localhost:{os.getenv('API_PORT', '8080')}")
ADMIN = os.getenv("ADMIN_TOKEN", "change-this-admin-token")
PROJECT = os.getenv("COMPOSE_PROJECT_NAME", "cloudwaste")
REDIS_URL = f"redis://127.0.0.1:{os.getenv('REDIS_PORT', '6379')}/0"
# design scenario sizes (Assignment 2 Table 10): VMs, dashboard users
LEVELS = {"idle": (0, 0), "low": (350, 8), "normal": (1500, 32), "peak": (5000, 120)}


def weekday_levels(hour_seconds: float) -> list[tuple[str, float]]:
    """A 24-hour weekday at Normal demand (Assignment 2 Appendix B and Figure 5): 1,500 VMs report all day; dashboard
    sessions follow a sine shape between 08:00 and 20:00 (base 3, peak 32). Each hour lasts `hour_seconds`."""
    phases = []
    for hour in range(24):
        shape = math.sin(math.pi * (hour + 0.5 - 8) / 12) if 8 <= hour < 20 else 0.0
        LEVELS[f"h{hour:02d}"] = (1500, round(3 + (32 - 3) * shape))
        phases.append((f"h{hour:02d}", hour_seconds))
    return phases
CPU_LIMIT = {"api": 0.5, "worker": 0.5, "dashboard": 0.5}       # keep in sync with docker-compose.yml
MEM_LIMIT_GB = {"api": 0.5, "worker": 2.0, "dashboard": 2.0}
NODE_MEM_GB = 6.8                                                  # Assignment 2 sec. 2.1 memory-based node rule


def container_counts() -> dict[str, int]:
    out = subprocess.run(["docker", "ps", "--filter", f"label=com.docker.compose.project={PROJECT}", "--format",
                          '{{.Label "com.docker.compose.service"}}'], capture_output=True, text=True).stdout
    counts: dict[str, int] = {}
    for svc in out.split():
        counts[svc] = counts.get(svc, 0) + 1
    return counts


def _mb(text: str) -> float:
    num = float("".join(ch for ch in text if ch in "0123456789."))
    return num * (1024 if "GiB" in text else 1 if "MiB" in text else 1 / 1024 if "KiB" in text else 1 / 1e6)


def docker_stats() -> dict[str, list[tuple[float, float]]]:
    """service -> [(cpu cores used, memory MB)] for this compose project's containers."""
    out = subprocess.run(["docker", "stats", "--no-stream", "--format", "{{json .}}"], capture_output=True, text=True).stdout
    by: dict[str, list[tuple[float, float]]] = {}
    for line in out.splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if not d.get("Name", "").startswith(PROJECT + "-"):
            continue
        svc = d["Name"][len(PROJECT) + 1:].rsplit("-", 1)[0]
        by.setdefault(svc, []).append((float(d["CPUPerc"].strip("%") or 0) / 100, _mb(d["MemUsage"].split("/")[0])))
    return by


def job_stats(since: float) -> dict:
    sql = (f"select count(*), coalesce(round(avg(duration_ms)),0), "
           f"coalesce(percentile_cont(0.95) within group (order by duration_ms),0), "
           f"count(*) filter (where status <> 'ok') from job_log where finished_at > to_timestamp({since})")
    r = subprocess.run(["docker", "compose", "exec", "-T", "postgres", "psql", "-U", os.getenv("POSTGRES_USER", "cloudwaste"),
                        "-d", os.getenv("POSTGRES_DB", "cloudwaste"), "-t", "-A", "-F", ",", "-c", sql],
                       capture_output=True, text=True, cwd=ROOT).stdout.strip()
    n, avg, p95, failed = (float(x) for x in r.split(","))
    return {"jobs": int(n), "job_avg_ms": avg, "job_p95_ms": round(p95, 1), "jobs_failed": int(failed)}


def pctl(xs: list[float], q: float):
    xs = sorted(xs)
    return round(1000 * xs[min(len(xs) - 1, int(len(xs) * q))], 1) if xs else ""


# Over-/under-provisioning (definitions used because the Assignment 2 Table 12 text is not in the repo - see
# docs/EXPERIMENT_RESULTS.md): "needed" containers keep api CPU <= 60 % of its limit and <= 5 waiting jobs per worker,
# with the policy minimums (api 2, worker 1). A sample is under-provisioned when provisioned < needed.
def needed(api_cores: float, backlog: int) -> tuple[int, int]:
    return max(2, math.ceil(api_cores / (CPU_LIMIT["api"] * 0.6))), max(1, math.ceil(backlog / 5))


def cost_rate(counts: dict[str, int]) -> tuple[int, float]:
    """Estimated $/hour of the compute layer if this container layout ran on EC2 m5.large nodes (memory rule)."""
    mem = sum(MEM_LIMIT_GB.get(k, 0) * n for k, n in counts.items())
    nodes = max(2, math.ceil(mem / NODE_MEM_GB))
    return nodes, round(nodes * cm.PRICE["ec2_m5_large"], 4)


def rebuild_summary(out_dir: Path) -> Path:
    """results/summary.csv = one row per run, rebuilt from every *_summary.json (union of columns, oldest first)."""
    runs = []
    for f in out_dir.glob("*_summary.json"):
        d = json.loads(f.read_text(encoding="utf-8"))
        if "label" in d and "generated_at" in d and "ingest_requests" in d:     # current format only
            runs.append({k: (json.dumps(v) if isinstance(v, dict) else v) for k, v in d.items()})
    runs.sort(key=lambda r: r["generated_at"])
    fields: list[str] = []
    for r in runs:
        fields += [k for k in r if k not in fields]
    path = out_dir / "summary.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, restval="")
        w.writeheader()
        w.writerows(runs)
    return path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--phases", default="low:90,normal:120,peak:180,normal:120,low:240")
    ap.add_argument("--tick-seconds", type=float, default=5.0)
    ap.add_argument("--vms-per-tenant", type=int, default=50)
    ap.add_argument("--vm-scale", type=float, default=1.0, help="multiply design VM counts (e.g. 0.5 on a small laptop)")
    ap.add_argument("--backfill-hours", type=float, default=6)
    ap.add_argument("--whatif-prob", type=float, default=0.2, help="chance a dashboard user action is a what-if POST")
    ap.add_argument("--sample-seconds", type=float, default=5.0)
    ap.add_argument("--probe", action="store_true", help="run experiments/availability_probe.py alongside")
    ap.add_argument("--measure", choices=["all", "main"], default="all",
                    help="main = scenario metrics from the first highest-load phase only (later phases = ramp-down)")
    ap.add_argument("--label", default="ramp")
    ap.add_argument("--note", default="", help="layout, e.g. autoscaled or static api=2 worker=1")
    a = ap.parse_args()
    if a.phases.startswith("weekday:"):                       # weekday:<seconds per hour>
        phases = weekday_levels(float(a.phases.split(":")[1]))
    else:
        phases = [(p.split(":")[0], float(p.split(":")[1])) for p in a.phases.split(",")]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = ROOT / "results"
    out_dir.mkdir(exist_ok=True)

    max_vms = max(int(LEVELS[name][0] * a.vm_scale) for name, _ in phases)
    n_tenants = math.ceil(max_vms / a.vms_per_tenant)
    s = requests.Session()
    s.mount("http://", requests.adapters.HTTPAdapter(pool_connections=300, pool_maxsize=300))
    tenants = []
    print(f"creating {n_tenants} tenants x {a.vms_per_tenant} VMs, back-fill {a.backfill_hours} h ...", flush=True)
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    for t in range(n_tenants):
        r = s.post(f"{API}/v1/admin/tenants", params={"name": f"{a.label}-{stamp}-{t}", "plan": "growth"},
                   headers={"X-Admin-Token": ADMIN}, timeout=30)
        r.raise_for_status()
        fleet = simcore.make_fleet(a.vms_per_tenant, 7000 + t)
        vms = [{k: v[k] for k in ("vm_id", "instance_type", "env", "owner", "seed", "profile", "need_cpu", "need_mem", "phase")} for v in fleet]
        samples = [{"vm_id": v["vm_id"], "ts": (now - timedelta(minutes=5 * i)).isoformat(), "cpu": c, "mem": m}
                   for i in range(int(a.backfill_hours * 12), 0, -1) for v in fleet
                   for c, m in [simcore.sample(v, now - timedelta(minutes=5 * i))]]
        s.post(f"{API}/v1/ingest", json={"vms": vms, "samples": samples}, headers={"X-API-Key": r.json()["api_key"]},
               timeout=120).raise_for_status()
        tenants.append((r.json()["api_key"], fleet))

    probe = None
    if a.probe:
        probe = subprocess.Popen([sys.executable, str(ROOT / "experiments" / "availability_probe.py"), "--seconds",
                                  str(int(sum(d for _, d in phases)) + 30), "--out", str(out_dir / f"probe_{a.label}_{stamp}.csv")])

    state = {"phase": phases[0][0], "tenants": 0, "users": 0, "measure": True}
    lock = threading.Lock()
    window = {"lat": [], "dash": [], "req": 0, "err": 0, "samples": 0, "whatif": 0}
    totals = {"req": 0, "err": 0, "samples": 0, "whatif": 0, "lat": [], "dash": []}
    stop = threading.Event()

    def record(kind: str, ok: bool, dt: float, n: int = 0):
        with lock:
            for d in ((window, totals) if state["measure"] else (window,)):
                d["req"] += 1
                if not ok:
                    d["err"] += 1
                elif kind == "ingest":
                    d["lat"].append(dt); d["samples"] += n
                elif kind == "dash":
                    d["dash"].append(dt)
                elif kind == "whatif":
                    d["whatif"] += 1

    def collector(idx: int):
        key, fleet = tenants[idx]
        rnd = random.Random(idx)
        time.sleep(rnd.uniform(0, a.tick_seconds))
        while not stop.is_set():
            t0 = time.time()
            if idx < state["tenants"]:
                ts = datetime.now(timezone.utc).replace(microsecond=0)
                body = {"vms": [], "samples": [{"vm_id": v["vm_id"], "ts": ts.isoformat(), "cpu": c, "mem": m}
                                               for v in fleet for c, m in [simcore.sample(v, ts)]]}
                try:
                    ok = s.post(f"{API}/v1/ingest", json=body, headers={"X-API-Key": key}, timeout=30).status_code == 200
                except requests.RequestException:
                    ok = False
                record("ingest", ok, time.time() - t0, len(body["samples"]))
            stop.wait(max(0.0, a.tick_seconds - (time.time() - t0)))

    def user(idx: int):
        rnd = random.Random(10_000 + idx)
        while not stop.is_set():
            if idx < state["users"] and state["tenants"]:
                key = tenants[rnd.randrange(state["tenants"])][0]
                t0 = time.time()
                try:
                    if rnd.random() < a.whatif_prob:
                        ok = s.post(f"{API}/v1/whatif", json={"strategy": rnd.choice(["S1", "S2", "S3"])},
                                    headers={"X-API-Key": key}, timeout=30).status_code == 200
                        record("whatif", ok, time.time() - t0)
                    else:
                        ok = s.get(f"{API}/v1/summary", headers={"X-API-Key": key}, timeout=30).status_code == 200
                        record("dash", ok, time.time() - t0)
                except requests.RequestException:
                    record("dash", False, time.time() - t0)
            stop.wait(rnd.uniform(3, 6))

    max_users = max(LEVELS[name][1] for name, _ in phases)
    threads = [threading.Thread(target=collector, args=(i,), daemon=True) for i in range(n_tenants)]
    threads += [threading.Thread(target=user, args=(i,), daemon=True) for i in range(max_users)]
    [t.start() for t in threads]

    rds = redis.Redis.from_url(REDIS_URL, decode_responses=True)
    ts_path = out_dir / f"{a.label}_{stamp}_timeseries.csv"
    fields = ["t_s", "utc", "phase", "active_vms", "users", "api", "worker", "dashboard", "api_cpu_pct_of_limit",
              "queue_length", "cpu_cores_total", "mem_mb_total", "cpu_cores_api", "cpu_cores_worker", "cpu_cores_postgres",
              "mem_mb_api", "mem_mb_worker", "mem_mb_dashboard", "mem_mb_postgres", "needed_api", "needed_worker", "ingest_p50_ms", "ingest_p95_ms", "dash_p95_ms", "requests", "errors", "samples",
              "whatif_posts", "est_nodes", "est_cost_usd_per_hour"]
    main_phase = max(phases, key=lambda p: LEVELS[p[0]][0])[0]
    seen_main = False
    t_start = time.time()
    rows = []
    measured: list[bool] = []
    with open(ts_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for name, dur in phases:
            vms, users = LEVELS[name]
            state["measure"] = a.measure == "all" or (name == main_phase and not seen_main)
            seen_main = seen_main or name == main_phase
            if name == "h01":                                  # the 01:00 nightly analysis of every tenant
                s.post(f"{API}/v1/admin/run/analyze", headers={"X-Admin-Token": ADMIN}, timeout=60).raise_for_status()
            state.update(phase=name, tenants=min(n_tenants, math.ceil(vms * a.vm_scale / a.vms_per_tenant)), users=users)
            print(f"[{time.time() - t_start:6.0f}s] phase {name}: {state['tenants'] * a.vms_per_tenant} VMs, {users} users", flush=True)
            phase_end = time.time() + dur
            while time.time() < phase_end:
                time.sleep(max(0.0, min(a.sample_seconds, phase_end - time.time())))
                counts = container_counts()
                ds = docker_stats()
                api_cores = sum(c for c, _ in ds.get("api", []))
                backlog = int(rds.llen("jobs"))
                need_api, need_worker = needed(api_cores, backlog)
                with lock:
                    lat, dash = sorted(window["lat"]), sorted(window["dash"])
                    snap = dict(window)
                    window.update(lat=[], dash=[], req=0, err=0, samples=0, whatif=0)
                nodes, rate = cost_rate(counts)
                row = {
                    "t_s": round(time.time() - t_start, 1), "utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "phase": name, "active_vms": state["tenants"] * a.vms_per_tenant, "users": users,
                    "api": counts.get("api", 0), "worker": counts.get("worker", 0), "dashboard": counts.get("dashboard", 0),
                    "api_cpu_pct_of_limit": round(100 * api_cores / (CPU_LIMIT["api"] * max(1, len(ds.get("api", [])))), 1),
                    "queue_length": backlog,
                    "cpu_cores_total": round(sum(c for v in ds.values() for c, _ in v), 3),
                    "mem_mb_total": round(sum(m for v in ds.values() for _, m in v), 1),
                    "cpu_cores_api": round(api_cores, 3), "cpu_cores_worker": round(sum(c for c, _ in ds.get("worker", [])), 3),
                    "cpu_cores_postgres": round(sum(c for c, _ in ds.get("postgres", [])), 3),
                    "mem_mb_api": round(sum(m for _, m in ds.get("api", [])), 1),
                    "mem_mb_worker": round(sum(m for _, m in ds.get("worker", [])), 1),
                    "mem_mb_dashboard": round(sum(m for _, m in ds.get("dashboard", [])), 1),
                    "mem_mb_postgres": round(sum(m for _, m in ds.get("postgres", [])), 1),
                    "needed_api": need_api, "needed_worker": need_worker,
                    "ingest_p50_ms": round(1000 * lat[len(lat) // 2], 1) if lat else "",
                    "ingest_p95_ms": round(1000 * lat[min(len(lat) - 1, int(len(lat) * 0.95))], 1) if lat else "",
                    "dash_p95_ms": round(1000 * dash[min(len(dash) - 1, int(len(dash) * 0.95))], 1) if dash else "",
                    "requests": snap["req"], "errors": snap["err"], "samples": snap["samples"], "whatif_posts": snap["whatif"],
                    "est_nodes": nodes, "est_cost_usd_per_hour": rate,
                }
                w.writerow(row); f.flush()
                rows.append(row)
                measured.append(state["measure"])
    stop.set()
    if probe:
        probe.wait(timeout=120)

    dur = time.time() - t_start
    all_rows = rows
    rows = [r for r, m in zip(rows, measured) if m]           # scenario metrics: measured phase(s) only
    mdur = len(rows) * a.sample_seconds if a.measure == "main" else dur
    # drain: no new load; wait until the queue is empty (max 10 min)
    t_load_end = time.time()
    while int(rds.llen("jobs")) > 0 and time.time() - t_load_end < 600:
        time.sleep(2)
    drain_s = round(time.time() - t_load_end, 1)
    js = job_stats(t_start)
    lat = sorted(totals["lat"])
    prov = [r["api"] + r["worker"] for r in rows]
    need = [r["needed_api"] + r["needed_worker"] for r in rows]
    under = [r for r in rows if r["api"] < r["needed_api"] or r["worker"] < r["needed_worker"]]
    counts_max = {k: max(r[k] for r in rows) for k in ("api", "worker", "dashboard")}
    counts_mean = {k: round(statistics.mean(r[k] for r in rows), 2) for k in ("api", "worker", "dashboard")}
    # monthly cost from the *measured* mean replicas -> memory rule -> EC2 nodes; DB/network/ops per design scenario
    level = max(phases, key=lambda p: LEVELS[p[0]][0])[0]
    d = cm.DESIGN[["low", "normal", "peak"].index(level)]
    nodes = max(2.0, sum(MEM_LIMIT_GB.get(k, 0) * v for k, v in counts_mean.items()) / NODE_MEM_GB)
    est = cm.monthly_cost(cm.Scenario(d.name, int(max(r["active_vms"] for r in rows)), nodes, d.db_hourly, d.db_gb,
                                      d.replica_gb, d.s3_gb, d.alb_units, d.nat_gateways, d.nat_gb, d.out_gb, d.ops_hours,
                                      d.monitoring_allowance, d.revenue, db_multi_az=d.db_multi_az))
    summary = {
        "label": a.label, "generated_at": stamp, "phases": a.phases, "tick_seconds": a.tick_seconds,
        "time_compression": f"1 collector tick (5 min) = {a.tick_seconds} s ({300 / a.tick_seconds:g}x)",
        "vms_per_tenant": a.vms_per_tenant, "tenants": n_tenants, "vm_scale": a.vm_scale, "duration_s": round(dur, 1),
        "max_vms": max(r["active_vms"] for r in rows), "max_users": max(r["users"] for r in rows),
        "requests": totals["req"], "errors": totals["err"], "samples": totals["samples"], "whatif_posts": totals["whatif"],
        "ingest_requests": len(lat), "ingest_p50_ms": pctl(lat, 0.50), "ingest_p95_ms": pctl(lat, 0.95),
        "ingest_p99_ms": pctl(lat, 0.99), "dashboard_api_p95_ms": pctl(totals["dash"], 0.95),
        "throughput_samples_per_s": round(totals["samples"] / mdur, 1), "throughput_req_per_s": round(totals["req"] / mdur, 2),
        **js, "jobs_per_min": round(js["jobs"] / (dur / 60), 2), "measure": a.measure,
        "cpu_cores_mean": round(statistics.mean(r["cpu_cores_total"] for r in rows), 3),
        "cpu_cores_peak": round(max(r["cpu_cores_total"] for r in rows), 3),
        "api_cpu_pct_of_limit_mean": round(statistics.mean(r["api_cpu_pct_of_limit"] for r in rows), 1),
        "api_cpu_pct_of_limit_peak": max(r["api_cpu_pct_of_limit"] for r in rows),
        "mem_mb_mean": round(statistics.mean(r["mem_mb_total"] for r in rows)),
        "mem_mb_peak": round(max(r["mem_mb_total"] for r in rows)),
        "max_replicas": counts_max, "mean_replicas": counts_mean,
        "max_queue_length": max(r["queue_length"] for r in rows), "queue_drain_s": drain_s,
        "over_provisioning_ratio": round(statistics.mean(prov) / statistics.mean(need), 2),
        "under_provisioned_time_pct": round(100 * len(under) / len(rows), 1),
        "est_nodes_mean": round(nodes, 2), "est_aws_cost_usd_month": round(est["total"], 2),
        "est_cost_per_vm": round(est["per_vm"], 3),
        "cost_usd_run_estimate": round(sum(r["est_cost_usd_per_hour"] for r in all_rows) * a.sample_seconds / 3600, 4),
        "note": a.note, "timeseries": ts_path.name,
    }
    (out_dir / f"{a.label}_{stamp}_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    rebuild_summary(out_dir)
    print(json.dumps(summary, indent=2))
    print(f"wrote {ts_path} and {a.label}_{stamp}_summary.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
