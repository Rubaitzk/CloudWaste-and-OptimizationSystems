"""Retain compose logs for a scenario/operation into results/logs/<scenario>/."""
from __future__ import annotations

import argparse
import subprocess
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", required=True, help="label, e.g. low / normal / peak / ops_rolling_update")
    ap.add_argument("--services", nargs="*", default=[])
    a = ap.parse_args()
    out_dir = ROOT / "results" / "logs" / a.scenario
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = out_dir / f"compose_{ts}.log"
    cmd = ["docker", "compose", "logs", "--no-color", "--timestamps", *a.services]
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    out.write_text(r.stdout + r.stderr, encoding="utf-8")
    print(f"wrote {out} ({out.stat().st_size} bytes)")
    return 0 if r.returncode == 0 else r.returncode


if __name__ == "__main__":
    raise SystemExit(main())
