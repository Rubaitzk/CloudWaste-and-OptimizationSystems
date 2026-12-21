"""Host-run control service for the web app's Load control room (laptop demo only).

    python host/control/control.py            # listens on 127.0.0.1:8090; nginx proxies /control/ to it

The browser cannot drive Docker, so this small service does it on the host: start/stop a load level or the full ramp
(experiments/ramp.py), start/stop the autoscaler, scale or kill a service, run a rolling update (APP_VERSION + S2
headroom) and roll it back, and report live container stats, the current load timeseries and scaling decisions.
Every call needs the X-Admin-Token header (ADMIN_TOKEN from .env). It binds to localhost and to the Docker host
gateway only, and is advisory-system tooling: it never touches anything outside this compose project.
"""
from __future__ import annotations

import csv
import json
import os
import secrets
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parents[2]
for _line in (ROOT / ".env").read_text(encoding="utf-8").splitlines() if (ROOT / ".env").exists() else []:
    _line = _line.strip()
    if _line and not _line.startswith("#") and "=" in _line:
        _k, _v = _line.split("=", 1)
        os.environ.setdefault(_k.strip(), _v.strip())
ADMIN_TOKEN = os.getenv("ADMIN_TOKEN", "change-this-admin-token")
PROJECT = os.getenv("COMPOSE_PROJECT_NAME", "cloudwaste")
LEVEL_PHASES = {"low": "low:{s}", "normal": "normal:{s}", "peak": "peak:{s}",
                "ramp": "low:60,normal:90,peak:150,normal:90,low:150,idle:120"}
sys.path.insert(0, str(ROOT / "experiments"))

app = FastAPI(title="CloudWaste control (host)", docs_url=None, redoc_url=None)
state: dict = {"load": None, "load_label": None, "load_level": None, "load_started": None, "scaler": None,
               "update": {"status": "idle"}}
lock = threading.Lock()


def admin(x_admin_token: str = Header(...)):
    if not secrets.compare_digest(x_admin_token, ADMIN_TOKEN):
        raise HTTPException(403, "bad admin token")


def sh(*cmd: str, env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(list(cmd), cwd=ROOT, capture_output=True, text=True, env={**os.environ, **(env or {})})


def containers() -> dict[str, list[dict]]:
    out = sh("docker", "stats", "--no-stream", "--format", "{{json .}}").stdout
    by: dict[str, list[dict]] = {}
    for line in out.splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        name = d.get("Name", "")
        if not name.startswith(PROJECT + "-"):
            continue
        svc = name[len(PROJECT) + 1:].rsplit("-", 1)[0]
        by.setdefault(svc, []).append({"name": name, "cpu_pct": float(d["CPUPerc"].strip("%") or 0),
                                       "mem": d["MemUsage"].split("/")[0].strip(), "mem_pct": float(d["MemPerc"].strip("%") or 0)})
    return by


def running(p) -> bool:
    return p is not None and p.poll() is None


@app.get("/control/status", dependencies=[Depends(admin)])
def status():
    with lock:
        load, scaler = state["load"], state["scaler"]
        return {"time": datetime.now(timezone.utc).isoformat(), "containers": containers(),
                "load": {"running": running(load), "level": state["load_level"], "label": state["load_label"],
                         "started": state["load_started"]},
                "autoscaler": {"running": running(scaler)}, "update": state["update"]}


class LoadIn(BaseModel):
    level: str                       # low | normal | peak | ramp | stop
    minutes: float = 10


@app.post("/control/load", dependencies=[Depends(admin)])
def load(body: LoadIn):
    with lock:
        if running(state["load"]):
            state["load"].terminate()
            state["load"] = None
        if body.level == "stop":
            state["load_level"] = None
            return {"running": False}
        if body.level not in LEVEL_PHASES:
            raise HTTPException(400, "level must be low, normal, peak, ramp or stop")
        phases = LEVEL_PHASES[body.level].format(s=int(body.minutes * 60))
        label = f"live_{body.level}"
        log = open(ROOT / "results" / "logs" / f"{label}.log", "w", encoding="utf-8")
        state["load"] = subprocess.Popen([sys.executable, str(ROOT / "experiments" / "ramp.py"), "--phases", phases,
                                          "--backfill-hours", "1", "--label", label, "--note", "web control room"],
                                         cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
        state.update(load_label=label, load_level=body.level, load_started=datetime.now(timezone.utc).isoformat())
        return {"running": True, "phases": phases}


class OnOff(BaseModel):
    on: bool


@app.post("/control/autoscaler", dependencies=[Depends(admin)])
def autoscaler(body: OnOff):
    with lock:
        if running(state["scaler"]):
            state["scaler"].terminate()
            state["scaler"] = None
        if body.on:
            log = open(ROOT / "results" / "logs" / "live_autoscaler.log", "w", encoding="utf-8")
            state["scaler"] = subprocess.Popen([sys.executable, str(ROOT / "host" / "autoscaler" / "autoscaler.py"), "--experiment",
                                                "--label", "web control room"], cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
        return {"running": running(state["scaler"])}


class ScaleIn(BaseModel):
    service: str
    replicas: int


@app.post("/control/scale", dependencies=[Depends(admin)])
def scale(body: ScaleIn):
    bounds = {"api": (1, 6), "worker": (1, 10)}
    if body.service not in bounds or not bounds[body.service][0] <= body.replicas <= bounds[body.service][1]:
        raise HTTPException(400, "api 1-6 or worker 1-10")
    r = sh("docker", "compose", "up", "-d", "--no-recreate", "--no-deps", "--scale", f"{body.service}={body.replicas}", body.service)
    return {"ok": r.returncode == 0, "detail": r.stderr[-300:]}


class KillIn(BaseModel):
    service: str


@app.post("/control/kill", dependencies=[Depends(admin)])
def kill(body: KillIn):
    if body.service not in ("api", "worker"):
        raise HTTPException(400, "only api or worker")
    ids = sh("docker", "ps", "-q", "--filter", f"label=com.docker.compose.project={PROJECT}",
             "--filter", f"label=com.docker.compose.service={body.service}").stdout.split()
    if len(ids) < 2:
        raise HTTPException(409, f"keep at least one {body.service}; scale up first")
    victim = ids[0]
    sh("docker", "kill", victim)
    return {"killed": victim[:12], "remaining": len(ids) - 1}


class UpdateIn(BaseModel):
    version: str = "1.1"
    s2_headroom: float = 1.25


def _roll(version: str, headroom: float):
    from ops_scenarios import roll, scale as ops_scale, wait_version
    env = {"APP_VERSION": version, "S2_HEADROOM": str(headroom)}
    t0 = time.time()
    try:
        steps = []
        for svc in ("api", "worker"):
            n = max(2, len(sh("docker", "ps", "-q", "--filter", f"label=com.docker.compose.project={PROJECT}",
                              "--filter", f"label=com.docker.compose.service={svc}").stdout.split()))
            ops_scale(svc, n)
            steps += [{"service": svc, **x} for x in roll(svc, env, n)]
            with lock:
                state["update"] = {"status": "running", "version": version, "steps": steps}
        wait_version(version)
        with lock:
            state["update"] = {"status": "done", "version": version, "s2_headroom": headroom, "steps": steps,
                               "seconds": round(time.time() - t0, 1)}
    except Exception as e:
        with lock:
            state["update"] = {"status": "failed", "version": version, "error": str(e)[:300]}


@app.post("/control/rolling-update", dependencies=[Depends(admin)])
def rolling_update(body: UpdateIn):
    with lock:
        if state["update"].get("status") == "running":
            raise HTTPException(409, "an update is already running")
        state["update"] = {"status": "running", "version": body.version, "steps": []}
    threading.Thread(target=_roll, args=(body.version, body.s2_headroom), daemon=True).start()
    return {"started": True}


@app.get("/control/timeseries", dependencies=[Depends(admin)])
def timeseries(rows: int = 120):
    label = state["load_label"]
    files = sorted((ROOT / "results").glob(f"{label}_*_timeseries.csv")) if label else []
    data = list(csv.DictReader(open(files[-1], newline="", encoding="utf-8")))[-rows:] if files else []
    return {"label": label, "rows": data}


@app.get("/control/events", dependencies=[Depends(admin)])
def events(rows: int = 40):
    f = ROOT / "results" / "scaling_events.csv"
    data = list(csv.DictReader(open(f, newline="", encoding="utf-8")))[-rows:] if f.exists() else []
    return {"rows": list(reversed(data))}


if __name__ == "__main__":
    # localhost only: Docker Desktop forwards host.docker.internal to it; the admin token guards every route.
    uvicorn.run(app, host=os.getenv("CONTROL_HOST", "127.0.0.1"), port=int(os.getenv("CONTROL_PORT", "8090")), log_level="warning")
