"""Host-run autoscaler (Stage 6): reads signals, applies host/autoscaler/policy.yaml, scales with `docker compose --scale`.

    python host/autoscaler/autoscaler.py --experiment            # compressed times (factor in policy.yaml)
    python host/autoscaler/autoscaler.py --experiment --prewarm-now
    python host/autoscaler/autoscaler.py --dry-run               # decide and log, never scale

Signals (every `interval_s`): api = mean CPU of api replicas as % of the 0.5 vCPU limit; dashboard = the higher of memory % of
limit and signed-in sessions per copy (open connections) against `sessions_per_copy`; worker = waiting jobs in Redis / running workers. Every decision that changes something
(or is blocked by a bound/cool-down/kill-switch) is appended to results/scaling_events.csv. After a scale-out the
script measures when the new capacity is serving: api = first /health answer from a new container through nginx;
worker = new heartbeat key in Redis and first job it finishes (job_log). Create the file host/autoscaler/STOP to freeze it.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import redis
import requests

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
for _line in (ROOT / ".env").read_text(encoding="utf-8").splitlines() if (ROOT / ".env").exists() else []:
    _line = _line.strip()
    if _line and not _line.startswith("#") and "=" in _line:
        _k, _v = _line.split("=", 1)
        os.environ.setdefault(_k.strip(), _v.strip())

from host.autoscaler.nodes import nodes_needed  # noqa: E402
from host.autoscaler.policy import (SvcState, dashboard_signal, decide, established, load_policy,  # noqa: E402
                                    prewarm_due)  # noqa: E402
from libs import queue as Q  # noqa: E402

PROJECT = os.getenv("COMPOSE_PROJECT_NAME", "cloudwaste")
API_URL = os.getenv("API_URL", f"http://localhost:{os.getenv('API_PORT', '8080')}")
REDIS_URL = f"redis://127.0.0.1:{os.getenv('REDIS_PORT', '6379')}/0"
CPU_LIMIT = {"api": 0.5, "worker": 0.5, "dashboard": 0.5}       # keep in sync with docker-compose.yml
FIELDS = ["timestamp", "event", "service", "signal", "value", "old", "new", "reason", "breach_started",
          "seconds_breach_to_decision", "seconds_to_serving", "mode"]
_csv_lock = threading.Lock()


def log_event(path: Path, row: dict) -> None:
    with _csv_lock:
        new = not path.exists()
        with open(path, "a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS)
            if new:
                w.writeheader()
            w.writerow({k: row.get(k, "") for k in FIELDS})
    print(json.dumps(row), flush=True)


def containers(service: str) -> list[str]:
    # oneoff=False leaves out `docker compose run` containers, which are not replicas
    out = subprocess.run(["docker", "ps", "-q", "--no-trunc", "--filter", f"label=com.docker.compose.project={PROJECT}",
                          "--filter", f"label=com.docker.compose.service={service}",
                          "--filter", "label=com.docker.compose.oneoff=False"], capture_output=True, text=True).stdout
    return [x[:12] for x in out.split()]                       # container hostname = first 12 chars of the id


def docker_stats() -> dict[str, list[tuple[float, float]]]:
    out = subprocess.run(["docker", "stats", "--no-stream", "--format", "{{json .}}"], capture_output=True, text=True).stdout
    by: dict[str, list[tuple[float, float]]] = {}
    for line in out.splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        name = d.get("Name", "")
        if not name.startswith(PROJECT + "-"):
            continue
        svc = name[len(PROJECT) + 1:].rsplit("-", 1)[0]
        cpu = float(d["CPUPerc"].strip("%") or 0)
        mem = float(d["MemPerc"].strip("%") or 0)
        by.setdefault(svc, []).append((cpu, mem))
    return by


def dashboard_sessions() -> int:
    total = 0
    for cid in containers("dashboard"):
        out = subprocess.run(["docker", "exec", cid, "cat", "/proc/net/tcp", "/proc/net/tcp6"], capture_output=True, text=True).stdout
        total += established(out, 8501)
    return total


def read_signals(rds, replicas: dict[str, int], dash_cfg: dict) -> dict[str, float | None]:
    stats = docker_stats()
    sig: dict[str, float | None] = {}
    api = stats.get("api", [])
    sig["api"] = sum(c for c, _ in api) / len(api) / (CPU_LIMIT["api"] * 100) * 100 if api else None
    dash = stats.get("dashboard", [])
    sig["dashboard"] = (dashboard_signal(max(m for _, m in dash), dashboard_sessions(), len(dash), dash_cfg)
                        if dash else None)
    try:
        waiting = int(rds.llen(Q.JOBS))
        sig["worker"] = waiting / max(1, replicas.get("worker", 1))
        sig["_queue"] = waiting
    except redis.RedisError:
        sig["worker"] = None
    return sig


def scale(service: str, n: int) -> None:
    subprocess.run(["docker", "compose", "up", "-d", "--no-recreate", "--no-deps", "--scale", f"{service}={n}", service],
                   cwd=ROOT, capture_output=True, text=True, check=True)


def measure_serving(service: str, before: set[str], t_decision: float, breach: float | None, events: Path, mode: str):
    """Background: time from the decision until a new replica serves (api via nginx, worker via heartbeat/first job)."""
    deadline = t_decision + 180
    new_ids: set[str] = set()
    while time.time() < deadline and not new_ids:
        new_ids = set(containers(service)) - before
        time.sleep(0.5)
    if not new_ids:
        return
    t_ready = None
    s = requests.Session()
    if service == "api":
        while time.time() < deadline and t_ready is None:
            try:
                if s.get(f"{API_URL}/health", timeout=2).json().get("host") in new_ids:
                    t_ready = time.time()
            except Exception:
                pass
            time.sleep(0.2)
    elif service == "worker":
        rds = redis.Redis.from_url(REDIS_URL, decode_responses=True)
        while time.time() < deadline and t_ready is None:
            if any(k.split(":")[2] in new_ids for k in rds.scan_iter(match=Q.HEARTBEAT_PREFIX + "*")):
                t_ready = time.time()
            time.sleep(0.2)
    if t_ready is None:
        return
    log_event(events, {
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"), "event": "serving", "service": service,
        "reason": f"new replica {sorted(new_ids)[0]} " + ("answered /health via nginx" if service == "api" else "heartbeat registered"),
        "seconds_to_serving": round(t_ready - t_decision, 2),
        "breach_started": datetime.fromtimestamp(breach, timezone.utc).isoformat(timespec="seconds") if breach else "",
        "seconds_breach_to_decision": round(t_decision - breach, 2) if breach else "", "mode": mode,
    })


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--policy", default=str(ROOT / "host" / "autoscaler" / "policy.yaml"))
    ap.add_argument("--experiment", action="store_true", help="compress policy durations (factor in policy.yaml)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--prewarm-now", action="store_true", help="fire the first pre-warm entry immediately (demo)")
    ap.add_argument("--duration", type=float, default=0, help="stop after N seconds (0 = run until Ctrl+C)")
    ap.add_argument("--events", default=None)
    ap.add_argument("--label", default="", help="run label written into the start row")
    a = ap.parse_args()

    pol = load_policy(a.policy)
    comp = float(pol["experiment_mode"]["compression"]) if (a.experiment or pol["experiment_mode"].get("enabled")) else 1.0
    mode = f"experiment x{comp:g}" if comp != 1 else "design"
    if a.dry_run:
        mode += " dry-run"
    events = Path(a.events) if a.events else ROOT / pol.get("events_csv", "results/scaling_events.csv")
    events.parent.mkdir(parents=True, exist_ok=True)
    kill = ROOT / pol.get("kill_switch_file", "host/autoscaler/STOP")
    rds = redis.Redis.from_url(REDIS_URL, decode_responses=True)
    states = {svc: SvcState() for svc in pol["services"]}
    fired: set[str] = set()
    nodes = 0
    t_end = time.time() + a.duration if a.duration else float("inf")
    print(f"autoscaler started mode={mode} interval={pol['interval_s']}s events={events}", flush=True)
    log_event(events, {"timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"), "event": "start", "mode": mode,
                       "reason": f"policy={Path(a.policy).name} run={a.label}"})

    while time.time() < t_end:
        loop_t0 = time.time()
        now_dt = datetime.now(timezone.utc)
        replicas = {svc: len(containers(svc)) for svc in pol["services"]}
        sig = read_signals(rds, replicas, pol["services"]["dashboard"])
        need = nodes_needed(replicas.get("api", 0), replicas.get("worker", 0), replicas.get("dashboard", 0))
        if need != nodes:                       # modelled: one laptop has no real nodes to add
            log_event(events, {"timestamp": now_dt.isoformat(timespec="seconds"), "event": "node_model", "service": "nodes",
                               "old": nodes or "", "new": need, "mode": mode, "reason": "reserved task memory, 85 % of 8 GB per node"})
            nodes = need
        frozen = kill.exists()

        entry = pol["prewarm"][0] if (a.prewarm_now and pol.get("prewarm")) else prewarm_due(now_dt, pol, fired)
        if a.prewarm_now:
            a.prewarm_now = False
        if entry:
            for svc, n in entry["set"].items():
                states[svc].hold_until = time.time() + float(entry.get("hold_s", 0)) / comp
                if replicas[svc] < n and not frozen and not a.dry_run:
                    before = set(containers(svc))
                    scale(svc, n)
                    threading.Thread(target=measure_serving, args=(svc, before, time.time(), None, events, mode), daemon=True).start()
                log_event(events, {"timestamp": now_dt.isoformat(timespec="seconds"), "event": "prewarm", "service": svc,
                                   "old": replicas[svc], "new": max(n, replicas[svc]), "mode": mode,
                                   "reason": f"scheduled pre-warm {entry['at_utc']} UTC, hold {entry.get('hold_s', 0)}s design"})
                replicas[svc] = max(n, replicas[svc])

        for svc, cfg in pol["services"].items():
            d = decide(replicas[svc], sig.get(svc), cfg, states[svc], time.time(), comp)
            if d.action == "none":
                continue
            row = {"timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"), "service": svc, "signal": cfg["signal"],
                   "value": round(sig[svc], 2) if sig.get(svc) is not None else "", "old": replicas[svc], "new": d.new,
                   "reason": d.reason, "mode": mode,
                   "breach_started": datetime.fromtimestamp(d.breach_started, timezone.utc).isoformat(timespec="seconds") if d.breach_started else "",
                   "seconds_breach_to_decision": round(time.time() - d.breach_started, 2) if d.breach_started else ""}
            if frozen or a.dry_run:
                row["event"] = "blocked"
                row["reason"] += " [kill switch]" if frozen else " [dry-run]" if a.dry_run else ""
                log_event(events, row)
                continue
            row["event"] = "scale_" + d.action
            before = set(containers(svc))
            t_dec = time.time()
            try:
                scale(svc, d.new)
            except subprocess.CalledProcessError as e:
                row["event"], row["reason"] = "error", f"{d.reason}; docker compose failed: {e.stderr.strip()[:200]}"
            log_event(events, row)
            if d.action == "out" and row["event"] == "scale_out":
                threading.Thread(target=measure_serving, args=(svc, before, t_dec, d.breach_started, events, mode), daemon=True).start()
        time.sleep(max(0.0, float(pol["interval_s"]) - (time.time() - loop_t0)))
    log_event(events, {"timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"), "event": "stop", "mode": mode})
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        pass
