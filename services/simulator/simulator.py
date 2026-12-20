"""Workload generator + collector agent.
Creates tenants, builds a fleet of VMs (4 instance sizes x 4 workload profiles), back-fills history, then sends live 5-minute
batches (time can be compressed with --tick-seconds). One batch per tenant per tick, with random jitter (burst smoothing)."""
import argparse, math, os, random, time
from datetime import datetime, timedelta, timezone
import requests

API = os.getenv("API_URL", "http://localhost:8080")
ADMIN = os.getenv("ADMIN_TOKEN", "change-this-admin-token")

# size mix copied from Assignment 1 Table 4 (16/14/8/2 of 40)
TYPES = [("m5.large", 2, 8, 16), ("m5.xlarge", 4, 16, 14), ("m5.2xlarge", 8, 32, 8), ("m5.4xlarge", 16, 64, 2)]
PROFILES = ["steady", "bursty", "diurnal", "idle"]


def make_fleet(n, seed):
    rnd = random.Random(seed)
    fleet = []
    for i in range(n):
        t = rnd.choices(TYPES, weights=[x[3] for x in TYPES])[0]
        prof = rnd.choices(PROFILES, weights=[3, 2, 3, 1.5])[0]
        # "true need" is deliberately much smaller than the purchased size -> waste exists to be found
        need_cpu = t[1] * rnd.uniform(0.08, 0.60)
        need_mem = t[2] * rnd.uniform(0.15, 0.65)
        fleet.append(dict(vm_id=f"vm-{seed}-{i:05d}", instance_type=t[0], vcpu=t[1], mem=t[2], profile=prof,
                          need_cpu=need_cpu, need_mem=need_mem,
                          env="dev/test" if rnd.random() < 0.3 else "production", owner=f"team-{rnd.randint(1, 6)}",
                          phase=rnd.uniform(0, 6.28)))
    return fleet


def sample(vm, ts, rnd):
    h = ts.hour + ts.minute / 60
    weekend = ts.weekday() >= 5
    p = vm["profile"]
    if p == "steady":
        f = 1.0 + rnd.gauss(0, 0.05)
    elif p == "bursty":
        f = 0.25 + (rnd.uniform(1.8, 3.2) if rnd.random() < 0.04 else 0) + rnd.gauss(0, 0.03)
    elif p == "diurnal":
        f = 0.15 + 0.85 * max(0, math.sin((h - 6) / 12 * math.pi)) * (0.35 if weekend else 1.0) + rnd.gauss(0, 0.03)
    else:  # idle
        f = 0.04 + abs(rnd.gauss(0, 0.01))
    if vm["env"] == "dev/test" and p != "steady" and (weekend or h < 8 or h >= 20):
        f *= 0.05                                    # dev/test boxes sit unused at night / weekends
    cpu = max(0.0, min(100.0, 100 * vm["need_cpu"] * max(f, 0) / vm["vcpu"]))
    mem = max(1.0, min(100.0, 100 * vm["need_mem"] * (0.9 + 0.1 * max(f, 0)) / vm["mem"] + rnd.gauss(0, 0.5)))
    return round(cpu, 2), round(mem, 2)


def post(session, key, vms, samples, retries=5):
    body = {"vms": vms, "samples": samples}
    for a in range(retries):
        try:
            r = session.post(f"{API}/v1/ingest", json=body, headers={"X-API-Key": key}, timeout=60)
            if r.status_code == 200:
                return r
        except requests.RequestException:
            pass
        time.sleep(min(2 ** a, 10))                  # retry buffer behaviour (design: keep unsent batches, de-dup by key)
    raise RuntimeError("could not deliver batch")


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
            vms = [{k: v[k] for k in ("vm_id", "instance_type", "env", "owner")} for v in fleet]
            buf, first = [], True
            for i in range(steps, 0, -1):
                ts = now - timedelta(minutes=i * a.step_min)
                for vm in fleet:
                    c, m = sample(vm, ts, rnd)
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
        for key, fleet, rnd in tenants:
            time.sleep(rnd.uniform(0, min(2, a.tick_seconds / 10)))      # jitter
            samples = [{"vm_id": vm["vm_id"], "ts": ts.isoformat(), "cpu": sample(vm, ts, rnd)[0], "mem": sample(vm, ts, rnd)[1]} for vm in fleet]
            post(s, key, [], samples)
        n += 1
        print(f"tick {n} sent", flush=True)
        time.sleep(max(0, a.tick_seconds - (time.time() - t0)))


if __name__ == "__main__":
    main()
