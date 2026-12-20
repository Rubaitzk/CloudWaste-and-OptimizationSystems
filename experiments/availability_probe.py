"""Runs in a second terminal while you kill a container / roll out an update. Proves (or disproves) zero downtime.
    python experiments/availability_probe.py --seconds 120 --out results/probe_kill_api.csv
Columns: time, http status, latency, which API replica answered, app version."""
import argparse, csv, time, os
from pathlib import Path
import requests

if Path(__file__).resolve().parents[1].joinpath(".env").exists():
    for _line in Path(__file__).resolve().parents[1].joinpath(".env").read_text().splitlines():
        _line = _line.strip()
        if _line and not _line.startswith("#") and "=" in _line:
            _k, _v = _line.split("=", 1)
            os.environ.setdefault(_k.strip(), _v.strip())

ap = argparse.ArgumentParser(); ap.add_argument("--seconds", type=int, default=120); ap.add_argument("--out", default="results/probe.csv")
ap.add_argument("--interval", type=float, default=0.5); a = ap.parse_args()
API = os.getenv("API_URL", f"http://localhost:{os.getenv('API_PORT', '8080')}")
os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
ok = bad = 0
with open(a.out, "w", newline="") as f:
    w = csv.writer(f); w.writerow(["time", "status", "latency_ms", "host", "version"])
    end = time.time() + a.seconds
    while time.time() < end:
        t0 = time.time()
        try:
            r = requests.get(f"{API}/health", timeout=3); st = r.status_code; j = r.json() if st == 200 else {}
        except Exception as e:
            st, j = "ERR", {}
        ok += st == 200; bad += st != 200
        w.writerow([time.strftime("%H:%M:%S"), st, round((time.time() - t0) * 1000), j.get("host", ""), j.get("version", "")]); f.flush()
        time.sleep(a.interval)
print(f"ok={ok} failed={bad} availability={100*ok/max(1,ok+bad):.2f}%")
