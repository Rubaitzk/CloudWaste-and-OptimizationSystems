"""Record the machine the experiments ran on -> results/machine_spec.json (Stage 7 preparation).

    python experiments/sysinfo.py
"""
from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(*cmd: str) -> str:
    try:
        return subprocess.run(list(cmd), capture_output=True, text=True, timeout=30).stdout.strip()
    except Exception as e:                       # tool missing -> record why
        return f"unavailable: {e}"


def main() -> int:
    info = json.loads(run("docker", "info", "--format", "{{json .}}") or "{}")
    spec = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "host_os": platform.platform(), "host_cpu": platform.processor(), "host_logical_cpus": os.cpu_count(),
        "python": platform.python_version(),
        "docker_server": info.get("ServerVersion"), "docker_os": info.get("OperatingSystem"),
        "docker_cpus": info.get("NCPU"), "docker_mem_gib": round(info.get("MemTotal", 0) / 2 ** 30, 2),
        "docker_storage_driver": info.get("Driver"), "compose": run("docker", "compose", "version", "--short"),
        "disk_free_gb": {d: round(shutil.disk_usage(d).free / 1e9, 1) for d in ("C:\\", "D:\\", "E:\\") if os.path.exists(d)}
        if os.name == "nt" else {"/": round(shutil.disk_usage("/").free / 1e9, 1)},
        "git_commit": run("git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"),
    }
    out = ROOT / "results" / "machine_spec.json"
    out.write_text(json.dumps(spec, indent=2), encoding="utf-8")
    print(json.dumps(spec, indent=2))
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
