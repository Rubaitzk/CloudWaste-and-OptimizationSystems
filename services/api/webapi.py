"""Endpoints for the web app (React front end): sign-in, self-service sign-up, overview, VMs, savings sandbox,
custom what-if, prices, plan, users, system status and architecture. Imported at the end of main.py and reuses its
pools, Redis client, RLS transaction helper and auth dependencies."""
from __future__ import annotations

import json
import re
import secrets
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, Optional

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

import main as M
from economics import billing
from libs import analysis as A
from libs import queue as Q
from libs.security import hash_password, new_totp_secret, otpauth_uri, verify_password, verify_totp

router = APIRouter(prefix="/v1")
PRICES_FILE = Path(__file__).resolve().parent / "economics" / "aws_ec2_prices_us-east-1.json"
SIGNUP_PER_IP_PER_HOUR = 10


# ---------- liveness of API replicas (for the architecture view) ----------
def _api_heartbeat():
    while True:
        try:
            if getattr(M, "rds", None) is not None:
                M.rds.set(f"api:hb:{M.HOST}", M.VERSION, ex=15)
        except Exception:
            pass
        time.sleep(5)


threading.Thread(target=_api_heartbeat, daemon=True).start()


# ---------- auth ----------
class LoginIn(BaseModel):
    identifier: str = Field(min_length=1, max_length=200)
    password: str = Field("", max_length=200)
    code: str = Field("", max_length=10)


def _code_once(username: str, secret: str, code: str) -> bool:
    """A correct code is accepted once only, so an observed code cannot be replayed."""
    return verify_totp(secret, code) and bool(M.rds.set(f"mfa:used:{username}:{code.strip()}", 1, nx=True, ex=90))


def _me(tenant_id: int, username: str, role: str) -> dict:
    with M.admin_pool.connection() as c:
        t = c.execute("SELECT id, name, display_name, plan, timezone, created_via FROM tenants WHERE id=%s", (tenant_id,)).fetchone()
    return {"tenant_id": tenant_id, "tenant": (t or {}).get("display_name") or (t or {}).get("name"),
            "tenant_slug": (t or {}).get("name"), "plan": (t or {}).get("plan"), "timezone": (t or {}).get("timezone"),
            "username": username, "role": role, "simulated": True}


@router.post("/auth/login")
def login(body: LoginIn):
    ident = body.identifier.strip()
    mfa = False
    with M.admin_pool.connection() as c:
        if ident.startswith("cw_"):
            row = M.find_tenant_by_key(c, ident)
            if not row or row["key_age_days"] > M.KEY_MAX_AGE_DAYS:
                raise HTTPException(401, "invalid credentials")
            who = (row["id"], row["name"], "admin")
        else:
            row = c.execute("SELECT tenant_id, username, role, password_hash, totp_secret, totp_enabled "
                            "FROM users WHERE username=%s", (ident,)).fetchone()
            if not row or not verify_password(body.password, row["password_hash"]):
                raise HTTPException(401, "invalid credentials")
            if row["totp_enabled"]:
                if not body.code:
                    return {"mfa_required": True}
                if not _code_once(row["username"], row["totp_secret"], body.code):
                    raise HTTPException(401, "wrong or already used code")
                mfa = True
            who = (row["tenant_id"], row["username"], row["role"])
        M._audit(c, who[0], who[1], "login", {"via": "web"})
    return {"token": M.new_session(*who, mfa=mfa), **_me(*who), "mfa_enabled": mfa}


@router.post("/auth/logout")
def logout(request: Request):
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        M.rds.delete(f"session:{M._hash(auth[7:].strip())}")
    return {"ok": True}


@router.get("/me")
def me(who: dict = Depends(M.principal)):
    return {**_me(who["tenant_id"], who["username"], who["role"]), "mfa_enabled": bool(who.get("mfa"))}


class CodeIn(BaseModel):
    code: str = Field(min_length=6, max_length=10)


def _signed_in_user(who: dict) -> str:
    if not who.get("session"):
        raise HTTPException(400, "two-step sign-in belongs to a user account, not an API key")
    return who["username"]


@router.post("/auth/mfa/setup")
def mfa_setup(who: dict = Depends(M.principal)):
    username, secret = _signed_in_user(who), new_totp_secret()
    with M.admin_pool.connection() as c:
        row = c.execute("UPDATE users SET totp_secret=%s WHERE username=%s AND tenant_id=%s AND NOT totp_enabled RETURNING id",
                        (secret, username, who["tenant_id"])).fetchone()
    if not row:
        raise HTTPException(409, "two-step sign-in is already on for this user")
    return {"secret": secret, "otpauth_uri": otpauth_uri(secret, username)}


@router.post("/auth/mfa/enable")
def mfa_enable(body: CodeIn, request: Request, who: dict = Depends(M.principal)):
    username = _signed_in_user(who)
    with M.admin_pool.connection() as c:
        row = c.execute("SELECT totp_secret FROM users WHERE username=%s AND tenant_id=%s",
                        (username, who["tenant_id"])).fetchone()
        if not row or not row["totp_secret"] or not _code_once(username, row["totp_secret"], body.code):
            raise HTTPException(400, "that code does not match")
        c.execute("UPDATE users SET totp_enabled=true WHERE username=%s AND tenant_id=%s", (username, who["tenant_id"]))
        M._audit(c, who["tenant_id"], username, "mfa_enable", {})
    token = request.headers.get("authorization", "")[7:].strip()
    M.rds.set(f"session:{M._hash(token)}", json.dumps({**who, "mfa": True}), keepttl=True)
    return {"mfa_enabled": True}


# ---------- self-service sign-up ----------
class SignupIn(BaseModel):
    company: str = Field(min_length=2, max_length=60)
    username: str = Field(min_length=3, max_length=40, pattern=r"^[A-Za-z0-9._-]+$")
    password: str = Field(min_length=8, max_length=200)
    vms: int = Field(40, ge=5, le=500)
    devtest_share: float = Field(0.3, ge=0.0, le=0.8)
    mix: Optional[dict[str, float]] = None
    timezone: str = "UTC"


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "company"


@router.post("/signup")
def signup(body: SignupIn, request: Request):
    ip = request.client.host if request.client else "unknown"
    key = f"signup:ip:{ip}:{int(time.time() // 3600)}"
    n = M.rds.incr(key)
    M.rds.expire(key, 3700)
    if n > SIGNUP_PER_IP_PER_HOUR:
        raise HTTPException(429, "too many sign-ups from this address, try again later")
    M._tz_ok(body.timezone)
    plan = billing.plan_for_vms(body.vms)
    api_key = "cw_" + secrets.token_urlsafe(24)
    slug = f"{_slug(body.company)}-{secrets.token_hex(2)}"
    with M.admin_pool.connection() as c:
        with c.transaction():
            if c.execute("SELECT 1 FROM users WHERE username=%s", (body.username,)).fetchone():
                raise HTTPException(409, "username already taken")
            t = c.execute(
                "INSERT INTO tenants(name, display_name, api_key_hash, timezone, plan, created_via) "
                "VALUES (%s,%s,%s,%s,%s,'signup') RETURNING id", (slug, body.company, M._hash(api_key), body.timezone, plan),
            ).fetchone()
            tid = t["id"]
            c.execute("INSERT INTO users(tenant_id, username, role, password_hash) VALUES (%s,%s,'admin',%s)",
                      (tid, body.username, hash_password(body.password)))
            M._audit(c, tid, body.username, "signup", {"vms": body.vms, "plan": plan})
    M.rds.set(f"signup:{tid}", json.dumps({"stage": "queued", "pct": 1}), ex=3600)
    Q.enqueue(M.rds, {"kind": "generate", "tenant_id": tid, "vms": body.vms, "mix": body.mix,
                      "devtest_share": body.devtest_share, "seed": tid, "days": 14})
    return {"token": M.new_session(tid, body.username, "admin"), "api_key": api_key, **_me(tid, body.username, "admin")}


@router.get("/signup/status")
def signup_status(tenant: int = Depends(M.tenant_from_key)):
    raw = M.rds.get(f"signup:{tenant}")
    if raw:
        return json.loads(raw)
    with M.tenant_tx(tenant) as c:
        has = c.execute("SELECT count(*) AS n FROM findings WHERE tenant_id=%s", (tenant,)).fetchone()["n"]
    return {"stage": "ready" if has else "unknown", "pct": 100 if has else 0}


# ---------- overview / VMs ----------
def _catalog(c) -> pd.DataFrame:
    rows = c.execute("SELECT * FROM price_catalog").fetchall()
    return pd.DataFrame(rows).set_index("instance_type").astype({"hourly_usd": float, "vcpu": float, "mem_gb": float})


@router.get("/overview")
def overview(tenant: int = Depends(M.tenant_from_key)):
    with M.tenant_tx(tenant) as c:
        cls = c.execute("SELECT classification, count(*) AS vms, coalesce(sum(monthly_cost),0)::float AS cost "
                        "FROM findings WHERE tenant_id=%s GROUP BY 1", (tenant,)).fetchall()
        strat = c.execute("SELECT strategy, count(*) AS vms, coalesce(sum(monthly_saving),0)::float AS saving, "
                          "coalesce(avg(perf_risk_pct),0)::float AS risk FROM recommendations WHERE tenant_id=%s GROUP BY 1 ORDER BY 1",
                          (tenant,)).fetchall()
        trend = c.execute(
            "SELECT date_trunc('day', hour) AS day, avg(avg_cpu)::float AS avg_cpu, avg(p95_cpu)::float AS p95_cpu "
            "FROM metrics_hourly WHERE tenant_id=%s AND hour >= now() - interval '15 days' GROUP BY 1 ORDER BY 1", (tenant,)).fetchall()
        top = c.execute(
            "SELECT * FROM (SELECT DISTINCT ON (r.vm_id) r.vm_id, r.strategy, r.current_type, r.recommended, "
            "r.monthly_saving::float AS saving, r.perf_risk_pct::float AS risk, f.classification "
            "FROM recommendations r JOIN findings f USING (tenant_id, vm_id) WHERE r.tenant_id=%s "
            "ORDER BY r.vm_id, r.monthly_saving DESC) best ORDER BY saving DESC LIMIT 6", (tenant,)).fetchall()
        t = c.execute("SELECT last_ingest_at FROM tenants WHERE id=%s", (tenant,)).fetchone()
        alerts = c.execute("SELECT count(*) AS n FROM alerts WHERE tenant_id=%s AND acknowledged_at IS NULL", (tenant,)).fetchone()["n"]
        last_run = c.execute("SELECT max(finished_at) AS t FROM job_log WHERE tenant_id=%s AND kind IN ('analyze','generate') AND status='ok'", (tenant,)).fetchone()["t"]
    spend = sum(r["cost"] for r in cls)
    waste = sum(r["cost"] for r in cls if r["classification"] in ("idle", "over-provisioned"))
    best = None
    if spend and _has_stats(tenant):
        best = _sandbox(tenant, {"sizing": "S2", "schedule": True})["summary"]
    return {"monthly_spend": round(spend, 2), "waste_cost": round(waste, 2), "classification": cls, "strategies": strat,
            "best_combined": best, "trend": trend, "top": top, "last_ingest_at": t["last_ingest_at"] if t else None,
            "last_analysis_at": last_run, "open_alerts": alerts}


@router.get("/vms")
def vms(tenant: int = Depends(M.tenant_from_key)):
    with M.tenant_tx(tenant) as c:
        return c.execute(
            "SELECT v.vm_id, v.instance_type, v.env, v.owner, f.classification, f.avg_cpu, f.p95_cpu, f.peak_cpu, f.avg_mem, "
            "f.peak_mem, f.monthly_cost::float AS monthly_cost, "
            "(SELECT max(monthly_saving)::float FROM recommendations r WHERE r.tenant_id=v.tenant_id AND r.vm_id=v.vm_id) AS best_saving "
            "FROM vms v LEFT JOIN findings f ON f.tenant_id=v.tenant_id AND f.vm_id=v.vm_id WHERE v.tenant_id=%s "
            "ORDER BY f.monthly_cost DESC NULLS LAST, v.vm_id", (tenant,)).fetchall()


def _reasons(f: dict, s: dict | None, cfg: dict) -> list[str]:
    if not f or not s:
        return ["Not analysed yet."]
    out = []
    cls = f["classification"]
    days = s.get("days") or 0
    if cls == "idle":
        out.append(f"Average CPU {s['avg_cpu']:.1f} % is below the {cfg['idle_avg']:g} % idle line and the peak "
                   f"{s['peak_cpu']:.1f} % never crossed {cfg['idle_peak']:g} % over {days:.0f} days.")
    elif cls == "over-provisioned":
        out.append(f"Average CPU {s['avg_cpu']:.1f} % is under {cfg['over_avg']:g} % and memory never went above "
                   f"{s['peak_mem']:.1f} % (line: {cfg['over_mem_peak']:g} %) over {days:.0f} days - it is bigger than it needs to be.")
    elif cls == "under-provisioned":
        out.append(f"{s['pct_sat']:.1f} % of samples were above 85 % CPU or memory (line: {cfg['under_pct']:g} %) - "
                   "it is too small and may slow the application down.")
    else:
        out.append(f"Average CPU {s['avg_cpu']:.1f} %, p95 {s['p95_cpu']:.1f} %: usage fits the size.")
    if s.get("env") == "dev/test":
        out.append(f"Dev/test VM: average {s['off_avg']:.1f} % and peak {s['off_peak']:.1f} % at nights and weekends.")
    return out


@router.get("/vms/{vm_id}")
def vm_detail(vm_id: str, tenant: int = Depends(M.tenant_from_key)):
    with M.tenant_tx(tenant) as c:
        inv = c.execute("SELECT vm_id, instance_type, env, owner FROM vms WHERE tenant_id=%s AND vm_id=%s", (tenant, vm_id)).fetchone()
        if not inv:
            raise HTTPException(404, "VM not found")
        f = c.execute("SELECT * FROM findings WHERE tenant_id=%s AND vm_id=%s", (tenant, vm_id)).fetchone()
        s = c.execute("SELECT * FROM vm_stats WHERE tenant_id=%s AND vm_id=%s", (tenant, vm_id)).fetchone()
        recs = c.execute("SELECT strategy, current_type, recommended, monthly_saving::float AS saving, perf_risk_pct::float AS risk "
                         "FROM recommendations WHERE tenant_id=%s AND vm_id=%s ORDER BY strategy", (tenant, vm_id)).fetchall()
        hourly = c.execute("SELECT hour, avg_cpu, p95_cpu, max_cpu, avg_mem, p95_mem, max_mem FROM metrics_hourly "
                           "WHERE tenant_id=%s AND vm_id=%s AND hour >= now() - interval '15 days' ORDER BY hour", (tenant, vm_id)).fetchall()
        price = c.execute("SELECT * FROM price_catalog WHERE instance_type=%s", (inv["instance_type"],)).fetchone()
    return {"vm": inv, "finding": f, "stats": s, "recommendations": recs, "hourly": hourly, "price": price,
            "reasons": _reasons(f, s, A.default_cfg())}


# ---------- savings sandbox ----------
class SandboxIn(BaseModel):
    thresholds: dict[str, float] = {}
    sizing: Literal["S1", "S2", "none"] = "S2"
    schedule: bool = True
    envs: Optional[list[str]] = None
    exclude: list[str] = []
    frontier: bool = False


def _has_stats(tenant: int) -> bool:
    with M.tenant_tx(tenant) as c:
        return bool(c.execute("SELECT 1 FROM vm_stats WHERE tenant_id=%s LIMIT 1", (tenant,)).fetchone())


def _sandbox(tenant: int, cfg_in: dict, frontier: bool = False) -> dict:
    t0 = time.perf_counter()
    with M.tenant_tx(tenant) as c:
        stats = pd.DataFrame(c.execute("SELECT * FROM vm_stats WHERE tenant_id=%s", (tenant,)).fetchall())
        cat = _catalog(c)
    if stats.empty:
        raise HTTPException(409, "no analysis yet - wait for the first analysis to finish")
    for col in ("n", "days", "avg_cpu", "p95_cpu", "p99_cpu", "peak_cpu", "avg_mem", "p95_mem", "p99_mem", "peak_mem",
                "pct_sat", "off_avg", "off_peak", "off_busy_pct"):
        stats[col] = stats[col].astype(float)
    cfg = A.sandbox_cfg(cfg_in.get("thresholds"))
    sizing, schedule = cfg_in.get("sizing", "S2"), bool(cfg_in.get("schedule", True))
    envs, exclude = cfg_in.get("envs"), cfg_in.get("exclude") or []
    plan = A.plan_custom(stats, cat, cfg, sizing, schedule, envs, exclude)
    out = {"summary": A.summarize_plan(plan), "config": {k: cfg[k] for k in A.SANDBOX_KEYS},
           "by_env": [{"env": e, **A.summarize_plan(g)} for e, g in plan.groupby("env")],
           "vms": plan.sort_values(["changed", "cost_before"], ascending=False).to_dict("records")}
    if frontier:
        out["frontier"] = A.frontier(stats, cat, cfg, sizing if sizing != "none" else "S2", schedule, envs, exclude)
    out["ms"] = round(1000 * (time.perf_counter() - t0), 1)
    out["note"] = "Estimate from stored per-VM percentiles; confirm with a full what-if (re-simulation)."
    return out


@router.post("/sandbox")
def sandbox(body: SandboxIn, tenant: int = Depends(M.tenant_from_key)):
    return _sandbox(tenant, body.model_dump(), body.frontier)


class CustomWhatIfIn(BaseModel):
    thresholds: dict[str, float] = {}
    sizing: Literal["S1", "S2", "none"] = "S2"
    schedule: bool = True
    envs: Optional[list[str]] = None
    exclude: list[str] = []


@router.post("/whatif/custom", dependencies=[Depends(M.require("whatif"))])
def whatif_custom(body: CustomWhatIfIn, tenant: int = Depends(M.tenant_from_key)):
    with M.tenant_tx(tenant) as c:
        c.execute("INSERT INTO usage_events(tenant_id,kind) VALUES (%s,'whatif')", (tenant,))
    job = {"kind": "whatif", "tenant_id": tenant, "strategy": "custom", "config": body.model_dump()}
    M.enqueue(job)
    return {"queued": True, "job_id": job.get("id")}


@router.get("/whatif")
def whatif_runs(tenant: int = Depends(M.tenant_from_key)):
    with M.tenant_tx(tenant) as c:
        return c.execute("SELECT * FROM whatif_runs WHERE tenant_id=%s ORDER BY id DESC LIMIT 50", (tenant,)).fetchall()


# ---------- prices and billing ----------
@router.get("/prices")
def prices(tenant: int = Depends(M.tenant_from_key)):
    snap = json.loads(PRICES_FILE.read_text(encoding="utf-8")) if PRICES_FILE.exists() else {"instances": []}
    with M.tenant_tx(tenant) as c:
        cat = c.execute("SELECT instance_type, vcpu, mem_gb, hourly_usd::float AS hourly_usd FROM price_catalog ORDER BY size_rank").fetchall()
        by_type = c.execute("SELECT v.instance_type, count(*) AS vms, coalesce(sum(f.monthly_cost),0)::float AS cost "
                            "FROM vms v LEFT JOIN findings f USING (tenant_id, vm_id) WHERE v.tenant_id=%s GROUP BY 1 ORDER BY 3 DESC", (tenant,)).fetchall()
        by_env = c.execute("SELECT v.env, count(*) AS vms, coalesce(sum(f.monthly_cost),0)::float AS cost "
                           "FROM vms v LEFT JOIN findings f USING (tenant_id, vm_id) WHERE v.tenant_id=%s GROUP BY 1 ORDER BY 3 DESC", (tenant,)).fetchall()
        by_owner = c.execute("SELECT coalesce(v.owner,'-') AS owner, count(*) AS vms, coalesce(sum(f.monthly_cost),0)::float AS cost "
                             "FROM vms v LEFT JOIN findings f USING (tenant_id, vm_id) WHERE v.tenant_id=%s GROUP BY 1 ORDER BY 3 DESC", (tenant,)).fetchall()
        n = c.execute("SELECT count(*) AS n FROM vms WHERE tenant_id=%s", (tenant,)).fetchone()["n"]
        plan = c.execute("SELECT plan FROM tenants WHERE id=%s", (tenant,)).fetchone()["plan"]
    plans = []
    for name, spec in billing.PLANS.items():
        ok = (spec["max_vms"] is None or n <= spec["max_vms"]) and n >= spec["min_vms"]
        plans.append({"plan": name, **spec, "fits": ok, "invoice": billing.invoice(name, n, 0).as_dict() if ok else None})
    return {"catalog": cat, "aws": snap, "by_type": by_type, "by_env": by_env, "by_owner": by_owner,
            "monitored_vms": n, "plan": plan, "plans": plans, "hours_per_month": A.HOURS_PER_MONTH}


class PlanIn(BaseModel):
    plan: Literal["community", "starter", "growth", "enterprise"]


@router.post("/tenant/plan", dependencies=[Depends(M.require("manage"))])
def set_plan(body: PlanIn, tenant: int = Depends(M.tenant_from_key)):
    with M.tenant_tx(tenant) as c:
        c.execute("UPDATE tenants SET plan=%s WHERE id=%s", (body.plan, tenant))
        M._audit(c, tenant, "web", "plan_change", {"plan": body.plan})
    return {"plan": body.plan}


@router.get("/users", dependencies=[Depends(M.require("manage"))])
def users(tenant: int = Depends(M.tenant_from_key)):
    with M.tenant_tx(tenant) as c:
        return c.execute("SELECT id, username, role, created_at FROM users WHERE tenant_id=%s ORDER BY id", (tenant,)).fetchall()


# ---------- system (under the hood) ----------
ARCHITECTURE = [
    {"id": "collector", "name": "Collector / simulator", "role": "Sends CPU and memory samples every 5 minutes per VM.",
     "aws": "Agent on customer VMs (or CloudWatch read-only role)", "runs_as": "simulator / load generator (host)", "limits": "-"},
    {"id": "nginx", "name": "Load balancer", "role": "Spreads requests over the API replicas and retries a failed one.",
     "aws": "Application Load Balancer", "runs_as": "nginx container", "limits": "-"},
    {"id": "api", "name": "Ingestion API", "role": "Authenticates tenants, stores samples, queues analysis, serves the app.",
     "aws": "ECS service on m5.large nodes (2-6 tasks)", "runs_as": "FastAPI container, 2-6 replicas", "limits": "0.5 vCPU / 0.5 GB each"},
    {"id": "redis", "name": "Job queue", "role": "Holds analysis and what-if jobs; reliable hand-over to workers.",
     "aws": "Amazon SQS + dead-letter queue", "runs_as": "Redis container", "limits": "0.5 vCPU / 256 MB"},
    {"id": "worker", "name": "Analysis workers", "role": "Classify VMs, plan S1/S2/S3, re-simulate what-ifs, roll-ups.",
     "aws": "ECS service (1-10 tasks)", "runs_as": "Python container, 1-10 replicas", "limits": "0.5 vCPU / 2 GB each"},
    {"id": "postgres", "name": "Database", "role": "Samples (daily partitions), roll-ups, findings; row-level security per tenant.",
     "aws": "RDS PostgreSQL, Multi-AZ", "runs_as": "PostgreSQL 16 container (single node)", "limits": "2 vCPU / 2 GB"},
    {"id": "web", "name": "Web app + dashboard", "role": "Customer workspace, under-the-hood views; Streamlit original on :8501.",
     "aws": "ECS dashboard service behind the ALB", "runs_as": "React app (nginx) + Streamlit container", "limits": "dashboard 0.5 vCPU / 2 GB"},
    {"id": "monitoring", "name": "Monitoring", "role": "Prometheus metrics, Grafana dashboards, autoscaler decisions.",
     "aws": "CloudWatch + Application Auto Scaling", "runs_as": "Prometheus, Grafana, host autoscaler", "limits": "-"},
]


@router.get("/system/status")
def system_status(who: dict = Depends(M.principal)):
    workers = sorted({k.split(":")[2] for k in M.rds.scan_iter(match=Q.HEARTBEAT_PREFIX + "*")})
    apis = sorted(k.split(":", 2)[2] for k in M.rds.scan_iter(match="api:hb:*"))
    minute = int(time.time() // 60)
    req = [int(M.rds.get(f"stats:req:{m}") or 0) for m in range(minute - 5, minute)]
    smp = [int(M.rds.get(f"stats:samples:{m}") or 0) for m in range(minute - 5, minute)]
    tenant = who["tenant_id"]
    with M.admin_pool.connection() as c:
        db = c.execute("SELECT pg_database_size(current_database()) AS b").fetchone()["b"]
        tenants = c.execute("SELECT count(*) AS n FROM tenants").fetchone()["n"]
        vms_all = c.execute("SELECT count(*) AS n FROM vms").fetchone()["n"]
    with M.tenant_tx(tenant) as c:
        mine = c.execute(
            "SELECT (SELECT count(*) FROM vms WHERE tenant_id=%(t)s) AS vms, "
            "(SELECT coalesce(sum(n),0) FROM metrics_hourly WHERE tenant_id=%(t)s) AS samples_rolled_up, "
            "(SELECT count(*) FROM job_log WHERE tenant_id=%(t)s) AS jobs, "
            "(SELECT count(*) FROM job_log WHERE tenant_id=%(t)s AND finished_at > now() - interval '1 hour') AS jobs_last_hour",
            {"t": tenant}).fetchone()
    return {"time": datetime.now(timezone.utc).isoformat(), "version": M.VERSION, "answered_by": M.HOST,
            "api_replicas": apis, "workers": workers, "queue": Q.queue_stats(M.rds),
            "requests_per_min": req, "samples_per_min": smp, "db_bytes": db, "tenants": tenants, "vms_total": vms_all,
            "this_tenant": mine, "isolation": "PostgreSQL row-level security (FORCE) on every tenant table; app role cw_app"}


@router.get("/system/architecture")
def architecture(who: dict = Depends(M.principal)):
    return {"components": ARCHITECTURE,
            "flows": [["collector", "nginx"], ["nginx", "api"], ["api", "postgres"], ["api", "redis"],
                      ["redis", "worker"], ["worker", "postgres"], ["postgres", "web"], ["monitoring", "api"],
                      ["monitoring", "worker"]]}
