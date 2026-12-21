"""Stage 7 driver: Low / Normal / Peak x {static baseline, autoscaled x N repetitions}, then the elasticity ramp.

    python experiments/run_all.py --reps 3              # ~1.5 h on the reference laptop
    python experiments/run_all.py --only peak --reps 1  # a subset

Each scenario run = experiments/ramp.py with phases "<scenario>:<secs>,idle:<secs>" and --measure main (the idle
phase lets the autoscaler scale in, and is excluded from the scenario metrics). Before every run the layout is reset
to the autoscaler minimum (api=2, worker=1) or to the static layout. Every run appends a row to results/summary.csv;
the autoscaler log for each autoscaled run goes to results/logs/<label>_autoscaler.log.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = {  # deliberately mismatched layouts to show over-/under-provisioning (Stage 7 item 2)
    "low": (6, 10, "static peak layout under Low load (over-provisioned)"),
    "normal": (2, 3, "static normal layout (make scale-normal)"),
    "peak": (2, 1, "static low layout under Peak load (under-provisioned)"),
}


def layout(api: int, worker: int) -> None:
    for attempt in range(3):                      # docker compose occasionally fails while containers are still stopping
        r = subprocess.run(["docker", "compose", "up", "-d", "--no-recreate", "--scale", f"api={api}", "--scale",
                            f"worker={worker}", "api", "worker"], cwd=ROOT, capture_output=True, text=True)
        if r.returncode == 0:
            break
        print(f"layout attempt {attempt + 1} failed: {r.stderr.strip()[-300:]}", flush=True)
        time.sleep(15)
    else:
        raise RuntimeError("could not set layout")
    time.sleep(10)


def ramp(label: str, phases: str, note: str, tick: float) -> None:
    cmd = [sys.executable, str(ROOT / "experiments" / "ramp.py"), "--phases", phases, "--measure", "main",
           "--tick-seconds", str(tick), "--probe", "--label", label, "--note", note]
    with open(ROOT / "results" / "logs" / f"{label}.log", "w", encoding="utf-8") as f:
        subprocess.run(cmd, cwd=ROOT, stdout=f, stderr=subprocess.STDOUT, check=False)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--only", default="low,normal,peak")
    ap.add_argument("--load-seconds", type=int, default=150)
    ap.add_argument("--idle-seconds", type=int, default=150)
    ap.add_argument("--tick-seconds", type=float, default=5.0)
    ap.add_argument("--skip-static", action="store_true")
    ap.add_argument("--first-rep", type=int, default=1)
    ap.add_argument("--ramp", action="store_true", help="also run the continuous low-normal-peak-normal-low ramp")
    a = ap.parse_args()
    (ROOT / "results" / "logs").mkdir(parents=True, exist_ok=True)
    for sc in a.only.split(","):
        phases = f"{sc}:{a.load_seconds},idle:{a.idle_seconds}"
        if not a.skip_static:
            api, worker, why = STATIC[sc]
            layout(api, worker)
            print(f"static {sc}: api={api} worker={worker}", flush=True)
            ramp(f"scen_{sc}_static", phases, f"static api={api} worker={worker}: {why}", a.tick_seconds)
        for r in range(a.first_rep, a.reps + 1):
            label = f"scen_{sc}_auto_r{r}"
            layout(2, 1)
            log = open(ROOT / "results" / "logs" / f"{label}_autoscaler.log", "w", encoding="utf-8")
            scaler = subprocess.Popen([sys.executable, str(ROOT / "host" / "autoscaler" / "autoscaler.py"), "--experiment",
                                       "--label", label], cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
            print(f"autoscaled {sc} rep {r}", flush=True)
            try:
                ramp(label, phases, "autoscaled (experiment mode x10), start api=2 worker=1", a.tick_seconds)
            finally:
                scaler.terminate()
                scaler.wait(timeout=30)
                log.close()
    if a.ramp:
        layout(2, 1)
        log = open(ROOT / "results" / "logs" / "ramp_autoscaler.log", "w", encoding="utf-8")
        scaler = subprocess.Popen([sys.executable, str(ROOT / "host" / "autoscaler" / "autoscaler.py"), "--experiment", "--label", "ramp"],
                                  cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
        try:
            cmd = [sys.executable, str(ROOT / "experiments" / "ramp.py"), "--phases", "low:90,normal:120,peak:180,normal:120,low:240",
                   "--probe", "--label", "ramp", "--note", "elasticity ramp, autoscaled x10"]
            with open(ROOT / "results" / "logs" / "ramp.log", "w", encoding="utf-8") as f:
                subprocess.run(cmd, cwd=ROOT, stdout=f, stderr=subprocess.STDOUT, check=False)
        finally:
            scaler.terminate()
            scaler.wait(timeout=30)
            log.close()
    layout(2, 1)
    print("done", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
