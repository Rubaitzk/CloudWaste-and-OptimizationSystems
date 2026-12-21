"""Rolling deployment with health checks and automatic rollback (ECS deployment circuit breaker in the design).

  python scripts/rolling_deploy.py --tag 1.1           build the images as <tag> and replace the replicas one by one
  python scripts/rolling_deploy.py --drill             deploy a good release, then a broken one, and record both
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import threading
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVICES = ["api", "worker", "dashboard"]
PROJECT = os.getenv("COMPOSE_PROJECT_NAME", "cloudwaste")


def sh(*args: str, tag: str = "latest", check: bool = True) -> str:
    r = subprocess.run(list(args), cwd=ROOT, capture_output=True, text=True, env={**os.environ, "APP_TAG": tag})
    if check and r.returncode:
        raise SystemExit(r.stderr.strip() or r.stdout)
    return r.stdout.strip()


def containers(service: str) -> list[str]:
    return sh("docker", "ps", "-a", "-q", "--filter", f"label=com.docker.compose.project={PROJECT}",
              "--filter", f"label=com.docker.compose.service={service}",
              "--filter", "label=com.docker.compose.oneoff=False").split()


def serving(service: str, cid: str) -> bool:
    """Does this replica do its job?"""
    if sh("docker", "inspect", cid, "--format", "{{.State.Running}} {{.RestartCount}}", check=False) != "true 0":
        return False
    if service == "worker":                                            # it has registered a heartbeat
        host = cid[:12]
        return bool(sh("docker", "compose", "exec", "-T", "redis", "redis-cli", "--scan", "--pattern", f"*{host}*"))
    url = "http://localhost:8000/health" if service == "api" else "http://localhost:8501/_stcore/health"
    probe = f"import urllib.request;urllib.request.urlopen('{url}',timeout=2)"
    return subprocess.run(["docker", "exec", cid, "python", "-c", probe], capture_output=True).returncode == 0


def roll(service: str, tag: str, timeout: float = 90) -> bool:
    """Replace one replica at a time; the old one is removed only after the new one serves. False = stopped."""
    old = containers(service)
    for victim in old:
        before = set(containers(service))
        sh("docker", "compose", "up", "-d", "--no-deps", "--no-recreate", "--no-build", "--scale",
           f"{service}={len(before) + 1}", service, tag=tag)
        new = [c for c in containers(service) if c not in before]
        deadline = time.time() + timeout
        while time.time() < deadline and not all(serving(service, c) for c in new):
            time.sleep(1)
        if not new or not all(serving(service, c) for c in new):
            for c in new:
                sh("docker", "rm", "-f", c)
            return False
        time.sleep(6)                                                  # let the load balancer pick the new replica up
        sh("docker", "stop", victim)
        sh("docker", "rm", victim)
    return True


def current_images() -> dict[str, str]:
    return {s: sh("docker", "inspect", containers(s)[0], "--format", "{{.Image}}") for s in SERVICES}


def deploy(tag: str) -> dict:
    """Roll every service to <tag>. On a failed health check, put the previous images back."""
    previous = current_images()
    for service, image in previous.items():
        sh("docker", "tag", image, f"cloudwaste-{service}:previous")
    started, done = time.time(), []
    for service in SERVICES:
        if not roll(service, tag):
            for s in done:
                roll(s, "previous")
            return {"tag": tag, "result": "rolled back", "failed_service": service,
                    "seconds": round(time.time() - started, 1), "images_unchanged": current_images() == previous}
        done.append(service)
    for service in SERVICES:
        sh("docker", "tag", f"cloudwaste-{service}:{tag}", f"cloudwaste-{service}:latest")
    return {"tag": tag, "result": "deployed", "seconds": round(time.time() - started, 1)}


def probe(stop: threading.Event, counts: dict) -> None:
    url = f"http://localhost:{os.getenv('API_PORT', '8080')}/health"
    while not stop.is_set():
        counts["sent"] += 1
        try:
            urllib.request.urlopen(url, timeout=5).read()
        except OSError:
            counts["failed"] += 1
        time.sleep(0.2)


def drill() -> None:
    counts, stop = {"sent": 0, "failed": 0}, threading.Event()
    thread = threading.Thread(target=probe, args=(stop, counts))
    sh("docker", "compose", "build", *SERVICES, tag="good")
    for s in SERVICES:                                   # a release whose program exits at once
        subprocess.run(["docker", "build", "-q", "-t", f"cloudwaste-{s}:broken", "-"], check=True, capture_output=True,
                       input=f'FROM cloudwaste-{s}:good\nCMD ["false"]\n', text=True)
    thread.start()
    try:
        good = deploy("good")
        bad = deploy("broken")
    finally:
        stop.set()
        thread.join()
    result = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "good_release": good,
              "broken_release": bad, "health_probes": counts}
    (ROOT / "results" / "rolling_deploy.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--tag")
    group.add_argument("--drill", action="store_true")
    a = ap.parse_args()
    if a.drill:
        drill()
    else:
        sh("docker", "compose", "build", *SERVICES, tag=a.tag)
        print(json.dumps(deploy(a.tag), indent=2))
