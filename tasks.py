"""Cross-platform task runner (mirrors the Makefile targets).

Usage:  python tasks.py <target> [extra args...]
Targets: up, down, reset, logs, seed, seed-db, test, scale-low, scale-normal, scale-peak, ps, demo,
         monitoring, autoscale, evidence, hooks, check-secrets, disk
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DISK_WARN_GB = 10.0
GB = 1024 ** 3


def run(cmd, **kw):
    print("+", " ".join(cmd))
    return subprocess.run(cmd, cwd=ROOT, check=False, **kw)


def compose(*args):
    return ["docker", "compose", *args]


def ensure_env():
    env, example = ROOT / ".env", ROOT / ".env.example"
    if not env.exists() and example.exists():
        shutil.copy(example, env)
        print("created .env from .env.example")


def disk_roots():
    if sys.platform != "win32":
        roots = ["/"]
        if ROOT.anchor and ROOT.anchor not in roots:
            roots.append(ROOT.anchor)
        return roots
    import ctypes

    kernel32 = ctypes.windll.kernel32
    kernel32.GetLogicalDrives.restype = ctypes.c_uint
    kernel32.GetDriveTypeW.argtypes = [ctypes.c_wchar_p]
    kernel32.GetDriveTypeW.restype = ctypes.c_uint
    mask = kernel32.GetLogicalDrives()
    fixed = []
    for i in range(26):
        if mask & (1 << i):
            root = f"{chr(ord('A') + i)}:\\"
            if kernel32.GetDriveTypeW(root) == 3:
                fixed.append(root)
    return fixed


def disk_space_rows():
    rows = []
    for root in disk_roots():
        try:
            usage = shutil.disk_usage(root)
        except OSError:
            continue
        if usage.total:
            rows.append((root, usage))
    return rows


def print_disk_space():
    print(f"Disk free space (warning threshold: {DISK_WARN_GB:.1f} GB):")
    low = []
    for root, usage in disk_space_rows():
        free_gb = usage.free / GB
        total_gb = usage.total / GB
        used_pct = 100 * usage.used / usage.total
        marker = "  <-- LOW" if free_gb < DISK_WARN_GB else ""
        print(f"  {root:<6} {free_gb:7.2f} GB free of {total_gb:7.2f} GB ({used_pct:5.1f}% used){marker}")
        if free_gb < DISK_WARN_GB:
            low.append(root)
    print(f"  repo: {ROOT}")
    return low


def check_disk_space(before):
    low = print_disk_space()
    if low:
        print(f"WARNING: {', '.join(low)} has less than {DISK_WARN_GB:.1f} GB free; refusing {before}.")
        if os.environ.get("ALLOW_LOW_DISK") == "1":
            print("ALLOW_LOW_DISK=1 is set - continuing despite low disk space.")
            return True
        print("Free space first, or set ALLOW_LOW_DISK=1 to override.")
        return False
    return True


def target_up():
    ensure_env()
    return run(compose("up", "-d", "--build"))


def target_down():
    return run(compose("down"))


def target_reset():
    return run(compose("down", "-v"))


def target_logs():
    return run(compose("logs", "-f", "--tail=50", "api", "worker"))


def target_seed():
    if not check_disk_space("simulator back-fill/load"):
        return 1
    return run(compose("--profile", "sim", "run", "--rm", "simulator",
                       "--tenants", "3", "--vms-per-tenant", "40", "--backfill-days", "14",
                       "--tick-seconds", "30", "--ticks", "10"))


def target_seed_db():
    """Bulk-load synthetic history straight into Postgres (scripts/seed_db.py); extra args pass through."""
    if not check_disk_space("bulk load"):
        return 1
    return run([sys.executable, "scripts/seed_db.py", *sys.argv[2:]])


def target_test():
    return run([sys.executable, "-m", "pytest", "-q", "tests"])


def target_scale(api, worker):
    return run(compose("up", "-d", "--no-recreate", "--scale", f"api={api}", "--scale", f"worker={worker}"))


def target_scale_low():
    return target_scale(1, 1)


def target_scale_normal():
    return target_scale(2, 3)


def target_scale_peak():
    return target_scale(4, 6)


def target_ps():
    rc = run(compose("ps"))
    run(["docker", "stats", "--no-stream"])
    return rc


def target_hooks():
    """Enable the versioned git hooks (.githooks): pre-commit secret guard."""
    return run(["git", "config", "core.hooksPath", ".githooks"])


def target_check_secrets():
    """Scan tracked files for real-looking credentials (extra args pass through, e.g. --staged)."""
    return run([sys.executable, "scripts/check_secrets.py", *sys.argv[2:]])


def target_disk():
    """Print free space for local disks and flag any drive below the 10 GB guard."""
    print_disk_space()
    return 0


def target_demo():
    """Build the web app, start the stack + host control service, create a demo tenant and open the web app."""
    ensure_env()
    if (ROOT / "web" / "package.json").exists():
        npm = "npm.cmd" if sys.platform == "win32" else "npm"
        if not (ROOT / "web" / "node_modules").exists():
            subprocess.run([npm, "ci"], cwd=ROOT / "web", check=False)
        subprocess.run([npm, "run", "build"], cwd=ROOT / "web", check=False)
    rc = run(compose("up", "-d", "--build"))
    if rc.returncode != 0:
        return rc
    subprocess.Popen([sys.executable, "host/control/control.py"], cwd=ROOT,
                     stdout=open(ROOT / "results" / "logs" / "control.log", "a"), stderr=subprocess.STDOUT)
    rc = run([sys.executable, "scripts/demo_tenant.py", *[x for x in sys.argv[2:] if x != "--no-browser"]])
    port = os.environ.get("API_PORT") or _env_value("API_PORT") or "8080"
    if rc.returncode == 0:
        print(f"Web app: http://localhost:{port}   Streamlit (original): http://localhost:8501   credentials: results/demo_credentials.txt")
        if "--no-browser" not in sys.argv:
            import webbrowser
            webbrowser.open(f"http://localhost:{port}")
    return rc


def _env_value(key):
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.startswith(key + "="):
                return line.split("=", 1)[1].strip()
    return None


def target_monitoring():
    """Start Prometheus/Grafana/cAdvisor; the host docker-stats exporter must run alongside (see infra/monitoring/)."""
    rc = run(compose("--profile", "monitoring", "up", "-d"))
    print("Grafana http://localhost:3000  Prometheus http://localhost:9090\n"
          "Per-container CPU/memory on Docker Desktop: python infra/monitoring/docker_stats_exporter.py --port 9101")
    return rc


def target_autoscale():
    """Run the autoscaler in experiment mode (extra args pass through, e.g. --dry-run)."""
    return run([sys.executable, "host/autoscaler/autoscaler.py", "--experiment", *sys.argv[2:]])


def target_evidence():
    """Zip results/ and the documentation folder (DOCS_DIR) into DOCS_DIR/evidence_<date>.zip."""
    import zipfile
    from datetime import date
    from libs.paths import DOCS_DIR
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    out = DOCS_DIR / f"evidence_{date.today().isoformat()}.zip"
    skip = {"node_modules", "_backup", "stages"}
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for base, prefix in ((ROOT / "results", "results"), (DOCS_DIR, "docs")):
            for p in sorted(base.rglob("*")):
                rel = p.relative_to(base)
                if (p.is_file() and not p.name.startswith(("raw_", "evidence_")) and p.name != "demo_credentials.txt"
                        and not skip & set(rel.parts)):
                    zf.write(p, f"{prefix}/{rel.as_posix()}")
    print(f"wrote {out}")
    return 0


TARGETS = {
    "up": target_up,
    "down": target_down,
    "reset": target_reset,
    "logs": target_logs,
    "seed": target_seed,
    "seed-db": target_seed_db,
    "test": target_test,
    "scale-low": target_scale_low,
    "scale-normal": target_scale_normal,
    "scale-peak": target_scale_peak,
    "ps": target_ps,
    "demo": target_demo,
    "monitoring": target_monitoring,
    "autoscale": target_autoscale,
    "evidence": target_evidence,
    "hooks": target_hooks,
    "check-secrets": target_check_secrets,
    "disk": target_disk,
}


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in TARGETS:
        print(__doc__)
        print("Available targets:", ", ".join(TARGETS))
        return 2
    result = TARGETS[sys.argv[1]]()
    return result.returncode if hasattr(result, "returncode") else result


if __name__ == "__main__":
    raise SystemExit(main())
