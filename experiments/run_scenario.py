"""Workload & elasticity experiment (Deliverable 3, section 3.3).

Example (after `docker compose up -d --build` and scaling the stack the way you want to test it):
    python experiments/run_scenario.py --scenario low    --note "api=1 worker=1"
    python experiments/run_scenario.py --scenario normal --note "api=2 worker=3"
    python experiments/run_scenario.py --scenario peak   --note "api=4 worker=6"
It sends compressed 'collector ticks' + simulated dashboard users, samples `docker stats`, and appends one row to results/summary.csv.
Time is compressed: one 5-minute collector tick becomes --tick-seconds real seconds. State this in the report.
"""
import argparse, csv, json, math, os, random, statistics, subprocess, sys, threading, time
from datetime import datetime, timezone
from pathlib import Path
import requests

ROOT = Path(__file__).resolve().parents[1]


def _load_dotenv(path: Path) -> None:
    """Pick up API_URL / ADMIN_TOKEN / POSTGRES_* from repo .env when not already set in the environment."""
    if path.exists():
        for line in path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


_load_dotenv(ROOT / ".env")        # must run before importing simulator: it reads API_URL at import time

sys.path.insert(0, str(ROOT / "services" / "simulator"))
sys.path.insert(0, str(ROOT / "economics"))
import simulator as sim            # reuse fleet + sample generator
import cost_model as cm

SCENARIOS = {  # design planning numbers from Assignment 2 Table 10
    "low":    dict(vms=350,  tenants=10, users=8,   design=cm.DESIGN[0]),
    "normal": dict(vms=1500, tenants=30, users=32,  design=cm.DESIGN[1]),
    "peak":   dict(vms=5000, tenants=80, users=120, design=cm.DESIGN[2]),
}
CPU_LIMIT = {"api": 0.5, "worker": 0.5, "dashboard": 0.25, "nginx": 0.5, "postgres": 2.0, "redis": 0.5}   # keep in sync with docker-compose.yml
MEM_LIMIT_GB = {"api": 0.5, "worker": 2.0, "dashboard": 2.0}
API = os.getenv("API_URL", "http://localhost:8080")
ADMIN = os.getenv("ADMIN_TOKEN", "change-this-admin-token")
PROJECT = os.getenv("COMPOSE_PROJECT_NAME", "cloudwaste")


def to_mb(s):
    s = s.strip(); n = float(''.join(c for c in s if c in '0123456789.'))
    return n * (1024 if 'GiB' in s else 1 if 'MiB' in s else 1 / 1024 if 'KiB' in s else 1 / 1e6)


def docker_stats():
    out = subprocess.run(["docker", "stats", "--no-stream", "--format", "{{json .}}"], capture_output=True, text=True).stdout
    rows = []
    for line in out.splitlines():
        d = json.loads(line)
        if not d["Name"].startswith(PROJECT + "-"):
            continue
        svc = d["Name"][len(PROJECT) + 1:].rsplit("-", 1)[0]
        rows.append((svc, float(d["CPUPerc"].strip("%")), to_mb(d["MemUsage"].split("/")[0])))
    return rows


def psql(sql):
    r = subprocess.run(["docker", "compose", "exec", "-T", "postgres", "psql", "-U", os.getenv("POSTGRES_USER", "cloudwaste"),
                        "-d", os.getenv("POSTGRES_DB", "cloudwaste"), "-t", "-A", "-c", sql], capture_output=True, text=True)
    return r.stdout.strip()


def pct(xs, p):
    return round(sorted(xs)[min(len(xs) - 1, int(len(xs) * p / 100))] * 1000, 1) if xs else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", choices=SCENARIOS, required=True)
    ap.add_argument("--vms", type=int, help="override VM count (e.g. smaller on a weak laptop - then say so in the report)")
    ap.add_argument("--ticks", type=int, default=12)
    ap.add_argument("--tick-seconds", type=float, default=10)
    ap.add_argument("--backfill-days", type=float, default=2)
    ap.add_argument("--step-min", type=int, default=30)
    ap.add_argument("--note", default="", help="how the stack was scaled, e.g. 'api=2 worker=3'")
    a = ap.parse_args()
    sc = SCENARIOS[a.scenario]
    vms = a.vms or sc["vms"]
    n_ten = sc["tenants"]
    per = max(1, vms // n_ten)
    s = requests.Session()
    s.mount("http://", requests.adapters.HTTPAdapter(pool_connections=200, pool_maxsize=200))
    tenants = []
    run_id = int(time.time())
    for t in range(n_ten):
        r = s.post(f"{API}/v1/admin/tenants", params={"name": f"{a.scenario}-{run_id}-{t}"}, headers={"X-Admin-Token": ADMIN}, timeout=30)
        r.raise_for_status()
        tenants.append((r.json()["api_key"], sim.make_fleet(per, run_id + t), random.Random(run_id + t)))
    print(f"seeding {n_ten} tenants x {per} VMs ...", flush=True)
    now = datetime.now(timezone.utc).replace(microsecond=0)
    from datetime import timedelta
    for key, fleet, rnd in tenants:
        vlist = [{k: v[k] for k in ("vm_id", "instance_type", "env", "owner")} for v in fleet]
        steps = int(a.backfill_days * 24 * 60 / a.step_min)
        buf = []
        for i in range(steps, 0, -1):
            ts = now - timedelta(minutes=i * a.step_min)
            for vm in fleet:
                c, m = sim.sample(vm, ts, rnd); buf.append({"vm_id": vm["vm_id"], "ts": ts.isoformat(), "cpu": c, "mem": m})
        sim.post(s, key, vlist, buf)

    lat, dash_lat, errors, samples_sent = [], [], [0], [0]
    lock = threading.Lock()
    stats_rows, qlen = [], []
    stop = threading.Event()
    t_start = time.time()

    def sampler():
        while not stop.is_set():
            ts = time.time() - t_start
            for svc, cpu, mem in docker_stats():
                stats_rows.append((ts, svc, cpu, mem))
            try: qlen.append((ts, s.get(f"{API}/stats", timeout=5).json()["queue_length"]))
            except Exception: pass
            stop.wait(4)

    def collector(key, fleet, rnd):
        for _ in range(a.ticks):
            t0 = time.time()
            time.sleep(rnd.uniform(0, a.tick_seconds * 0.5))           # jitter
            ts = datetime.now(timezone.utc).replace(microsecond=0)
            body = {"vms": [], "samples": [{"vm_id": v["vm_id"], "ts": ts.isoformat(), "cpu": (x := sim.sample(v, ts, rnd))[0], "mem": x[1]} for v in fleet]}
            t1 = time.time()
            try:
                r = s.post(f"{API}/v1/ingest", json=body, headers={"X-API-Key": key}, timeout=30)
                ok = r.status_code == 200
            except requests.RequestException:
                ok = False
            with lock:
                if ok: lat.append(time.time() - t1); samples_sent[0] += len(body["samples"])
                else: errors[0] += 1
            time.sleep(max(0, a.tick_seconds - (time.time() - t0)))

    def dashboard_user():
        rnd = random.Random()
        end = t_start + a.ticks * a.tick_seconds
        while time.time() < end:
            key = rnd.choice(tenants)[0]
            for path in ("/v1/summary", "/v1/findings"):
                t1 = time.time()
                try:
                    ok = s.get(f"{API}{path}", headers={"X-API-Key": key}, timeout=30).status_code == 200
                except requests.RequestException:
                    ok = False
                with lock:
                    if ok: dash_lat.append(time.time() - t1)
                    else: errors[0] += 1
            time.sleep(rnd.uniform(3, 6))

    threading.Thread(target=sampler, daemon=True).start()
    th = [threading.Thread(target=collector, args=t) for t in tenants] + [threading.Thread(target=dashboard_user) for _ in range(sc["users"])]
    [t.start() for t in th]; [t.join() for t in th]
    t_load_end = time.time()
    while qlen and qlen[-1][1] > 0 and time.time() - t_load_end < 600:      # time for workers to drain the queue
        time.sleep(2)
    drain = round(time.time() - t_load_end, 1)
    stop.set()
    jobs = psql(f"select count(*), coalesce(round(avg(duration_ms)),0), coalesce(max(duration_ms),0) from job_log where finished_at > to_timestamp({t_start})")

    by_t = {}
    for ts, svc, cpu, mem in stats_rows:
        d = by_t.setdefault(round(ts / 4), {}); d.setdefault(svc, []).append((cpu, mem))
    tot_cpu, tot_mem = [], []
    for d in by_t.values():
        tot_cpu.append(sum(c for v in d.values() for c, _ in v)); tot_mem.append(sum(m for v in d.values() for _, m in v))
    counts = {}
    for d in by_t.values():
        for svc, v in d.items(): counts[svc] = max(counts.get(svc, 0), len(v))
    limit_cores = sum(CPU_LIMIT.get(k, 0) * n for k, n in counts.items())
    app_mem_gb = sum(MEM_LIMIT_GB.get(k, 0) * n for k, n in counts.items())
    nodes = max(2, math.ceil(app_mem_gb / 6.8))                                # same rule as Assignment 2 section 2.1
    d = sc["design"]
    est = cm.monthly_cost(cm.Scenario(d.name, vms, nodes, d.db_hourly, d.db_gb, d.replica_gb, d.s3_gb, d.alb_units, d.nat_gateways, d.nat_gb, d.out_gb, d.ops_hours, d.monitoring_allowance, d.revenue, db_multi_az=d.db_multi_az))
    dur = time.time() - t_start
    row = {
        "scenario": a.scenario, "timestamp": datetime.now().isoformat(timespec="seconds"), "note": a.note,
        "vms": per * n_ten, "tenants": n_ten, "dashboard_users": sc["users"], "ticks": a.ticks, "tick_seconds": a.tick_seconds,
        "ingest_requests": len(lat), "samples_ingested": samples_sent[0], "errors": errors[0],
        "ingest_p50_ms": pct(lat, 50), "ingest_p95_ms": pct(lat, 95), "dashboard_api_p95_ms": pct(dash_lat, 95),
        "throughput_samples_per_s": round(samples_sent[0] / dur, 1), "throughput_req_per_s": round((len(lat) + len(dash_lat)) / dur, 2),
        "cpu_cores_used_mean": round(statistics.mean(tot_cpu) / 100, 2) if tot_cpu else None,
        "cpu_cores_used_peak": round(max(tot_cpu) / 100, 2) if tot_cpu else None,
        "cpu_util_of_limits_pct": round(100 * statistics.mean(tot_cpu) / 100 / limit_cores, 1) if tot_cpu and limit_cores else None,
        "mem_used_mb_mean": round(statistics.mean(tot_mem)) if tot_mem else None, "mem_used_mb_peak": round(max(tot_mem)) if tot_mem else None,
        "containers": json.dumps(counts), "max_queue_length": max([q for _, q in qlen], default=0), "queue_drain_s": drain,
        "analysis_jobs_count_avg_max_ms": jobs, "est_aws_nodes": nodes, "est_aws_cost_usd_month": round(est["total"], 2),
        "est_cost_per_vm": round(est["per_vm"], 3), "duration_s": round(dur, 1),
    }
    Path("results").mkdir(exist_ok=True)
    Path(f"results/raw_{a.scenario}_{run_id}.json").write_text(json.dumps({"row": row, "docker_stats": stats_rows, "queue": qlen, "ingest_lat": lat, "dash_lat": dash_lat}))
    new = not Path("results/summary.csv").exists()
    with open("results/summary.csv", "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(row)); w.writeheader() if new else None; w.writerow(row)
    print(json.dumps(row, indent=2))


if __name__ == "__main__":
    main()
