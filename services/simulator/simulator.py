"""Workload generator + collector agent.
Creates tenants, builds a fleet of VMs (4 instance sizes x 4 workload profiles), back-fills history, then sends live 5-minute
batches (time can be compressed with --tick-seconds). One batch per tenant per tick, with random jitter (burst smoothing)."""
import argparse, gzip, hashlib, json, os, random, sys, time
from datetime import datetime, timedelta, timezone
from pathlib import Path
import requests

_HERE = Path(__file__).resolve().parent
ROOT = _HERE if (_HERE / "libs").is_dir() else _HERE.parents[1]   # container: /app has libs/; repo: services/<svc>/
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import libs.simcore as simcore
from spool import Spool

API = os.getenv("API_URL", "http://localhost:8080")
ADMIN = os.getenv("ADMIN_TOKEN", "change-this-admin-token")


def make_fleet(n, seed):
    return simcore.make_fleet(n, seed)


def sample(vm, ts, rnd=None):
    return simcore.sample(vm, ts, rnd)


SPOOL_DIR = Path(os.getenv("SPOOL_DIR", "/tmp/cloudwaste-spool"))


def _send(session, key, body: bytes) -> bool:
    """One delivery attempt. False = keep the batch and try later; a batch the service rejects as invalid is dropped."""
    try:
        r = session.post(f"{API}/v1/ingest", data=body, timeout=60,
                         headers={"X-API-Key": key, "Content-Type": "application/json", "Content-Encoding": "gzip"})
    except requests.RequestException:
        return False
    if r.status_code in (400, 413, 422):
        print(f"batch rejected ({r.status_code}): {r.text[:200]}", flush=True)
        return True
    return r.status_code == 200


def post(session, key, vms, samples) -> None:
    """Send a gzip-compressed batch; whatever cannot be delivered waits in the on-disk buffer."""
    spool = Spool(SPOOL_DIR / hashlib.sha256(key.encode()).hexdigest()[:12])
    body = gzip.compress(json.dumps({"vms": vms, "samples": samples}).encode())
    spool.flush(lambda b: _send(session, key, b))
    if spool.files() or not _send(session, key, body):
        spool.add(body)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tenants", type=int, default=2)
    ap.add_argument("--vms-per-tenant", type=int, default=20)
    ap.add_argument("--backfill-days", type=float, default=14)
    ap.add_argument("--step-min", type=int, default=5, help="minutes between back-filled samples")
    ap.add_argument("--tick-seconds", type=float, default=300, help="real seconds between live batches (compress for tests)")
    ap.add_argument("--ticks", type=int, default=0, help="live ticks to send (0 = run forever)")
    ap.add_argument("--chunk", type=int, default=20000)
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    s = requests.Session()
    tenants = []
    for t in range(a.tenants):
        r = s.post(f"{API}/v1/admin/tenants", params={"name": f"tenant-{t+1}"}, headers={"X-Admin-Token": ADMIN}, timeout=30)
        r.raise_for_status()
        tenants.append((r.json()["api_key"], make_fleet(a.vms_per_tenant, a.seed * 1000 + t), random.Random(a.seed + t)))
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    now -= timedelta(minutes=now.minute % 5)
    if a.backfill_days > 0:
        steps = int(a.backfill_days * 24 * 60 / a.step_min)
        for key, fleet, rnd in tenants:
            vms = [{k: v[k] for k in ("vm_id", "instance_type", "env", "owner", "seed", "profile", "need_cpu", "need_mem", "phase")} for v in fleet]
            buf, first = [], True
            for i in range(steps, 0, -1):
                ts = now - timedelta(minutes=i * a.step_min)
                for vm in fleet:
                    c, m = simcore.sample(vm, ts)
                    buf.append({"vm_id": vm["vm_id"], "ts": ts.isoformat(), "cpu": c, "mem": m})
                if len(buf) >= a.chunk:
                    post(s, key, vms if first else [], buf); buf, first = [], False
            if buf or first:
                post(s, key, vms if first else [], buf)
        print(f"back-fill done: {a.tenants} tenants x {a.vms_per_tenant} VMs x {steps} samples", flush=True)
    n = 0
    while a.ticks == 0 or n < a.ticks:
        t0 = time.time()
        ts = datetime.now(timezone.utc).replace(microsecond=0)
        # each collector waits a random 0-60 s before sending (scaled down when time is compressed)
        offsets = sorted((rnd.uniform(0, min(60, a.tick_seconds / 5)), i) for i, (_, _, rnd) in enumerate(tenants))
        for offset, i in offsets:
            key, fleet, rnd = tenants[i]
            time.sleep(max(0, t0 + offset - time.time()))
            samples = [{"vm_id": vm["vm_id"], "ts": ts.isoformat(), "cpu": smp[0], "mem": smp[1]}
                       for vm in fleet for smp in [simcore.sample(vm, ts)]]
            post(s, key, [], samples)
        n += 1
        print(f"tick {n} sent", flush=True)
        time.sleep(max(0, a.tick_seconds - (time.time() - t0)))


if __name__ == "__main__":
    main()
