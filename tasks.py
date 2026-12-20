"""Cross-platform task runner (mirrors the Makefile targets).

Usage:  python tasks.py <target> [extra args...]
Targets: up, down, reset, logs, seed, test, scale-low, scale-normal, scale-peak, ps, demo,
         hooks, check-secrets
"""
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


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
    return run(compose("--profile", "sim", "run", "--rm", "simulator",
                       "--tenants", "3", "--vms-per-tenant", "40", "--backfill-days", "14",
                       "--tick-seconds", "30", "--ticks", "10"))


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


def target_demo():
    ensure_env()
    rc = run(compose("up", "-d", "--build"))
    if rc.returncode == 0:
        target_seed()
        print("Dashboard: http://localhost:8501   API docs: http://localhost:8080/docs")
    return rc


TARGETS = {
    "up": target_up,
    "down": target_down,
    "reset": target_reset,
    "logs": target_logs,
    "seed": target_seed,
    "test": target_test,
    "scale-low": target_scale_low,
    "scale-normal": target_scale_normal,
    "scale-peak": target_scale_peak,
    "ps": target_ps,
    "demo": target_demo,
    "hooks": target_hooks,
    "check-secrets": target_check_secrets,
}


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in TARGETS:
        print(__doc__)
        print("Available targets:", ", ".join(TARGETS))
        return 2
    return TARGETS[sys.argv[1]]().returncode


if __name__ == "__main__":
    raise SystemExit(main())
