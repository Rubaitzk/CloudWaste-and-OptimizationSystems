"""Ingestion + query API (FastAPI). Stateless: scale with `docker compose up --scale api=N`.

Tenant-scoped data access uses the non-superuser `cw_app` role with PostgreSQL RLS (`app.tenant_id` set locally per
transaction). Admin/auth/delete operations use the admin connection. Redis is used for the job queue, throttles,
rate-limit counters and deletion confirmation tokens.
"""
from __future__ import annotations

import csv
import io
import json
import logging
import os
import secrets
import socket
import time
import zlib
import zipfile
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timezone
from typing import Literal, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import psycopg
import redis
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool, PoolTimeout
from pydantic import BaseModel, Field

from db.migrate import run_migrations
from economics import billing
from libs import archive
from libs import queue as Q
from libs.roles import can
from libs.security import hash_api_key, hash_password, legacy_hash_api_key

DB_URL = os.getenv("DATABASE_URL", "postgresql://cloudwaste:change-me@localhost:5432/cloudwaste")
APP_DB_URL = os.getenv("APP_DATABASE_URL", DB_URL)
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
ADMIN_TOKEN = os.getenv("ADMIN_TOKEN", "change-this-admin-token")
MIN_INTERVAL = int(os.getenv("ANALYSIS_MIN_INTERVAL", "60"))
VERSION = os.getenv("APP_VERSION", "1.0")
HOST = socket.gethostname()
RATE_LIMIT = int(os.getenv("RATE_LIMIT_PER_MINUTE", "600"))
MAX_REQUEST_BYTES = int(os.getenv("MAX_REQUEST_BYTES", "2000000"))
DELETE_TOKEN_TTL = 300
KEY_MAX_AGE_DAYS = int(os.getenv("KEY_MAX_AGE_DAYS", "90"))   # Assignment 2 Table 5: rotate every 90 days
KEY_WARN_DAYS = 14
MFA_REQUIRED = os.getenv("MFA_REQUIRED_FOR_ADMINS", "1") != "0"

logging.basicConfig(level=logging.INFO, format='{"t":"%(asctime)s","lvl":"%(levelname)s","host":"' + HOST + '","msg":"%(message)s"}')
log = logging.getLogger("api")

admin_pool: ConnectionPool
app_pool: ConnectionPool
rds: redis.Redis
counters = {"ingest_requests": 0, "ingest_samples": 0, "errors": 0}
_key_cache: dict[str, tuple[float, dict]] = {}
KEY_CACHE_TTL = float(os.getenv("KEY_CACHE_TTL_SECONDS", "30"))  # bounds how long a rotated key stays valid on other replicas

REQUEST_COUNT = Counter("cloudwaste_api_requests_total", "API requests", ["method", "route", "status"])
REQUEST_LATENCY = Histogram("cloudwaste_api_request_duration_seconds", "API request latency", ["method", "route"])
INGEST_SAMPLES = Counter("cloudwaste_ingest_samples_total", "Accepted metric samples")
QUEUE_JOBS = Gauge("cloudwaste_queue_jobs", "Waiting jobs in Redis queue")
QUEUE_PROCESSING = Gauge("cloudwaste_queue_processing", "Jobs currently in processing lists")
QUEUE_DEAD = Gauge("cloudwaste_queue_dead", "Jobs in dead-letter list")
DB_POOL_CONNECTIONS = Gauge("cloudwaste_db_pool_connections", "Application DB pool connections")


@asynccontextmanager
async def lifespan(app: FastAPI):
    global admin_pool, app_pool, rds
    applied = run_migrations(DB_URL)
    admin_pool = ConnectionPool(DB_URL, min_size=1, max_size=6, kwargs={"row_factory": dict_row}, open=False,
                                check=ConnectionPool.check_connection)
    admin_pool.open(wait=True, timeout=60)
    app_pool = ConnectionPool(APP_DB_URL, min_size=1, max_size=10, kwargs={"row_factory": dict_row}, open=False,
                              check=ConnectionPool.check_connection)
    app_pool.open(wait=True, timeout=60)
    rds = redis.Redis.from_url(REDIS_URL, decode_responses=True)
    log.info("api started version=%s migrations_applied=%s", VERSION, applied)
    yield
    app_pool.close()
    admin_pool.close()


app = FastAPI(title="Cloud Resource Waste Detection API", version=VERSION, lifespan=lifespan)


# ---------- helpers ----------
def _hash(key: str) -> str:
    return hash_api_key(key)


@contextmanager
def tenant_tx(tenant_id: int):
    with app_pool.connection() as conn:
        with conn.transaction():
            conn.execute("SELECT set_config('app.tenant_id', %s, true)", (str(tenant_id),))
            yield conn


def _audit(conn, tenant_id: int | None, actor: str, action: str, detail: dict | None = None):
    row = conn.execute(
        "INSERT INTO audit_log(tenant_id, actor, action, detail) VALUES (%s, %s, %s, %s) RETURNING id",
        (tenant_id, actor, action, Jsonb(detail or {})),
    ).fetchone()
    return row["id"] if row else None


def _check_rate_limit(tenant: int) -> None:
    if RATE_LIMIT <= 0:
        return
    key = f"ratelimit:{tenant}:{int(time.time() // 60)}"
    n = rds.incr(key)
    if n == 1:
        rds.expire(key, 120)
    if n > RATE_LIMIT:
        raise HTTPException(status_code=429, detail="rate limit exceeded", headers={"Retry-After": "60"})


def find_tenant_by_key(c, key: str) -> Optional[dict]:
    """Tenant row for an API key, upgrading a pre-0008 unkeyed hash on first use."""
    cols = "id, name, plan, timezone, extract(epoch FROM now() - api_key_created_at) / 86400 AS key_age_days"
    row = c.execute(f"SELECT {cols} FROM tenants WHERE api_key_hash = %s", (_hash(key),)).fetchone()
    if row:
        return row
    row = c.execute(f"SELECT {cols} FROM tenants WHERE api_key_hash = %s", (legacy_hash_api_key(key),)).fetchone()
    if row:
        c.execute("UPDATE tenants SET api_key_hash = %s WHERE id = %s", (_hash(key), row["id"]))
    return row


def _lookup_key(x_api_key: str) -> dict:
    h = _hash(x_api_key)
    hit = _key_cache.get(h)
    if hit and time.monotonic() - hit[0] < KEY_CACHE_TTL:
        return hit[1]
    with admin_pool.connection() as c:
        row = find_tenant_by_key(c, x_api_key)
    if not row:
        raise HTTPException(401, "invalid API key")
    if row["key_age_days"] > KEY_MAX_AGE_DAYS:
        raise HTTPException(401, f"API key expired after {KEY_MAX_AGE_DAYS} days; rotate it")
    _key_cache[h] = (time.monotonic(), row)
    return row


SESSION_TTL = int(os.getenv("SESSION_TTL_SECONDS", "43200"))     # web app sign-in lasts 12 h


def new_session(tenant_id: int, username: str, role: str, mfa: bool = False) -> str:
    token = "cws_" + secrets.token_urlsafe(32)
    rds.set(f"session:{_hash(token)}",
            json.dumps({"tenant_id": tenant_id, "username": username, "role": role, "mfa": mfa, "session": True}),
            ex=SESSION_TTL)
    return token


def principal(response: Response, x_api_key: Optional[str] = Header(None),
              authorization: Optional[str] = Header(None)) -> dict:
    """Who is calling: a tenant API key (acts as tenant admin) or a web session token (`Authorization: Bearer`)."""
    if authorization and authorization.lower().startswith("bearer "):
        raw = rds.get(f"session:{_hash(authorization[7:].strip())}")
        if not raw:
            raise HTTPException(401, "session expired or invalid")
        who = json.loads(raw)
    elif x_api_key:
        row = _lookup_key(x_api_key)
        who = {"tenant_id": row["id"], "username": row["name"], "role": "admin"}
        days_left = KEY_MAX_AGE_DAYS - float(row["key_age_days"])
        if days_left <= KEY_WARN_DAYS:
            response.headers["X-Key-Expires-Days"] = str(int(days_left))
    else:
        raise HTTPException(401, "missing credentials")
    _check_rate_limit(who["tenant_id"])
    return who


def tenant_from_key(who: dict = Depends(principal)) -> int:
    return who["tenant_id"]


def require(action: str):
    """Role gate for an action (libs/roles.py): viewer < analyst < admin; billing sees usage."""
    def dep(who: dict = Depends(principal)) -> dict:
        if not can(who["role"], action):
            raise HTTPException(403, f"role '{who['role']}' may not {action}")
        # people who can manage a company must have two-step sign-in; collector API keys are machines
        if action == "manage" and MFA_REQUIRED and who.get("session") and not who.get("mfa"):
            raise HTTPException(403, "turn on two-step sign-in (Settings) before managing the company")
        return who
    return dep


def admin_only(x_admin_token: str = Header(...)):
    if not secrets.compare_digest(x_admin_token, ADMIN_TOKEN):
        raise HTTPException(403, "bad admin token")


def _tz_ok(value: str) -> str:
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError):
        raise HTTPException(400, f"invalid timezone: {value}")
    return value


@app.middleware("http")
async def limits_and_metrics(request: Request, call_next):
    cl = request.headers.get("content-length")
    if cl:
        try:
            if int(cl) > MAX_REQUEST_BYTES:
                return JSONResponse({"detail": "request too large"}, status_code=413)
        except ValueError:
            pass
    t0 = time.perf_counter()
    response = await call_next(request)
    route = getattr(request.scope.get("route"), "path", request.url.path)
    labels = (request.method, route)
    REQUEST_COUNT.labels(labels[0], labels[1], str(response.status_code)).inc()
    REQUEST_LATENCY.labels(*labels).observe(time.perf_counter() - t0)
    try:                                       # per-minute request counter for the web app's live system view
        k = f"stats:req:{int(time.time() // 60)}"
        rds.incr(k)
        rds.expire(k, 900)
    except Exception:
        pass
    return response


def db_retry(work, attempts: int = 10, delay: float = 0.5):
    """Run a database action again if the connection drops, so a restart or failover delays a request instead of failing it.
    Only for actions that are safe to repeat."""
    for attempt in range(attempts):
        try:
            return work()
        except (psycopg.OperationalError, PoolTimeout):
            if attempt == attempts - 1:
                raise
            time.sleep(delay)


class GzipRequest:
    """Accept `Content-Encoding: gzip` request bodies (collector batches), with the same size limit after unpacking."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or dict(scope["headers"]).get(b"content-encoding") != b"gzip":
            return await self.app(scope, receive, send)
        chunks, size, more = [], 0, True
        while more:
            message = await receive()
            chunks.append(message.get("body", b""))
            size += len(chunks[-1])
            more = message.get("more_body", False) and size <= MAX_REQUEST_BYTES
        unpack = zlib.decompressobj(16 + zlib.MAX_WBITS)
        try:
            body = unpack.decompress(b"".join(chunks), MAX_REQUEST_BYTES + 1)
        except zlib.error:
            return await JSONResponse({"detail": "bad gzip body"}, status_code=400)(scope, receive, send)
        if size > MAX_REQUEST_BYTES or len(body) > MAX_REQUEST_BYTES:
            return await JSONResponse({"detail": "request too large"}, status_code=413)(scope, receive, send)
        headers = [(k, v) for k, v in scope["headers"] if k not in (b"content-encoding", b"content-length")]
        headers.append((b"content-length", str(len(body)).encode()))

        async def replay():
            return {"type": "http.request", "body": body, "more_body": False}

        return await self.app({**scope, "headers": headers}, replay, send)


app.add_middleware(GzipRequest)


def component_status() -> dict[str, bool]:
    """Health of each part of the service. No tenant data."""
    def answers(check) -> bool:
        try:
            check()
            return True
        except Exception:
            return False

    def database():
        with admin_pool.connection(timeout=2) as c:
            c.execute("SELECT 1")

    def standby():
        with admin_pool.connection(timeout=2) as c:
            assert c.execute("SELECT count(*) AS n FROM pg_stat_replication").fetchone()["n"] >= 1

    def workers():
        assert next(iter(rds.scan_iter(match=Q.HEARTBEAT_PREFIX + "*", count=1000)), None)

    def storage():
        archive.client()

    checks = {"Collection and API": lambda: None, "Database": database, "Standby database": standby,
              "Job queue": rds.ping, "Analysis workers": workers}
    if archive.enabled():
        checks["File storage"] = storage
    return {name: answers(check) for name, check in checks.items()}


@app.get("/status")
def status_page(format: Literal["html", "json"] = "html"):
    """Public status page (Assignment 2 sec. on availability)."""
    parts = component_status()
    overall = "All systems working" if all(parts.values()) else "Some parts are not working"
    now = datetime.now(timezone.utc).strftime("%d %b %Y, %H:%M UTC")
    if format == "json":
        return {"status": overall, "components": parts, "checked_at": now}
    rows = "".join(f'<tr><td>{name}</td><td class="{"up" if ok else "down"}">{"Working" if ok else "Not working"}</td></tr>'
                   for name, ok in parts.items())
    return Response(f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<meta http-equiv="refresh" content="30"><title>CloudWaste status</title>
<style>body{{font:16px/1.5 Georgia,serif;max-width:34rem;margin:3rem auto;padding:0 1rem;color:#1c1c1c}}
table{{width:100%;border-collapse:collapse}}td{{padding:.6rem 0;border-bottom:1px solid #ddd}}td+td{{text-align:right}}
.up{{color:#1d6b35}}.down{{color:#a3271b;font-weight:bold}}small{{color:#666}}</style>
<h1>CloudWaste status</h1><p><strong>{overall}.</strong></p><table>{rows}</table>
<p><small>Checked {now}. This page refreshes every 30 seconds.</small></p></html>""", media_type="text/html")


# ---------- models ----------
class VmIn(BaseModel):
    vm_id: str
    instance_type: str
    env: str = "production"
    owner: Optional[str] = None
    seed: Optional[int] = None
    profile: Optional[str] = None
    need_cpu: Optional[float] = None
    need_mem: Optional[float] = None
    phase: Optional[float] = None


class SampleIn(BaseModel):
    vm_id: str
    ts: datetime
    cpu: float = Field(ge=0, le=100)
    mem: float = Field(ge=0, le=100)


class IngestIn(BaseModel):
    vms: list[VmIn] = []
    samples: list[SampleIn]


class WhatIfIn(BaseModel):
    strategy: str = Field(pattern="^S[123]$")


class UserIn(BaseModel):
    username: str = Field(min_length=3, max_length=60)
    password: str = Field(min_length=6, max_length=200)
    role: Literal["viewer", "analyst", "admin", "billing"] = "viewer"


def enqueue(job: dict, throttle_tenant: Optional[int] = None) -> bool:
    if throttle_tenant is not None:
        if not rds.set(f"analyze_lock:{throttle_tenant}", 1, nx=True, ex=MIN_INTERVAL):
            return False
    Q.enqueue(rds, job)
    return True


# ---------- endpoints ----------
@app.get("/health")
def health():
    def ping_db():
        with admin_pool.connection(timeout=2) as c:
            c.execute("SELECT 1")

    try:
        db_retry(ping_db)
        rds.ping()
    except Exception as e:
        raise HTTPException(503, f"unhealthy: {e}")
    return {"status": "ok", "host": HOST, "version": VERSION}


@app.get("/stats")
def stats():
    q = Q.queue_stats(rds)
    return {"host": HOST, "version": VERSION, **counters, **q}


@app.get("/metrics", include_in_schema=False)
def metrics():
    q = Q.queue_stats(rds)
    QUEUE_JOBS.set(q["queue_length"])
    QUEUE_PROCESSING.set(q["processing"])
    QUEUE_DEAD.set(q["dead"])
    try:
        stats_ = app_pool.get_stats()
        DB_POOL_CONNECTIONS.set(stats_.get("pool_size", 0))
    except Exception:
        pass
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/v1/admin/tenants", dependencies=[Depends(admin_only)])
def create_tenant(name: str, timezone_name: str = Query("UTC", alias="timezone"), plan: str = "community"):
    if plan not in billing.PLANS:
        raise HTTPException(400, f"unknown plan: {plan}")
    _tz_ok(timezone_name)
    key = "cw_" + secrets.token_urlsafe(24)
    with admin_pool.connection() as c:
        row = c.execute(
            "INSERT INTO tenants(name, api_key_hash, timezone, plan) VALUES (%s, %s, %s, %s) "
            "ON CONFLICT (name) DO UPDATE SET api_key_hash = EXCLUDED.api_key_hash, api_key_created_at = now(), "
            "timezone = EXCLUDED.timezone, plan = EXCLUDED.plan RETURNING id, name, plan, timezone",
            (name, _hash(key), timezone_name, plan),
        ).fetchone()
        _audit(c, row["id"], "admin", "tenant_create", {"name": name, "plan": plan, "timezone": timezone_name})
    _key_cache.clear()
    return {"tenant_id": row["id"], "name": row["name"], "plan": row["plan"], "timezone": row["timezone"], "api_key": key}


@app.post("/v1/admin/tenants/{tenant_id}/rotate-key", dependencies=[Depends(admin_only)])
def rotate_key_admin(tenant_id: int):
    key = "cw_" + secrets.token_urlsafe(24)
    with admin_pool.connection() as c:
        row = c.execute("UPDATE tenants SET api_key_hash=%s, api_key_created_at=now() WHERE id=%s RETURNING id", (_hash(key), tenant_id)).fetchone()
        if not row:
            raise HTTPException(404, "tenant not found")
        _audit(c, tenant_id, "admin", "key_rotate", {"via": "admin"})
    _key_cache.clear()
    return {"tenant_id": tenant_id, "api_key": key}


@app.post("/v1/tenant/rotate-key", dependencies=[Depends(require("manage"))])
def rotate_key_self(tenant: int = Depends(tenant_from_key)):
    key = "cw_" + secrets.token_urlsafe(24)
    with tenant_tx(tenant) as c:
        c.execute("UPDATE tenants SET api_key_hash=%s, api_key_created_at=now() WHERE id=%s", (_hash(key), tenant))
        _audit(c, tenant, "api_key", "key_rotate", {"via": "tenant"})
    _key_cache.clear()
    return {"tenant_id": tenant, "api_key": key}


@app.post("/v1/admin/run/{job}", dependencies=[Depends(admin_only)])
def run_scheduled_now(job: Literal["analyze", "report"]):
    """Operator: start the nightly analysis or the monthly reports now instead of waiting for the schedule."""
    with admin_pool.connection() as c:
        ids = [r["id"] for r in c.execute(
            "SELECT id FROM tenants t WHERE EXISTS (SELECT 1 FROM vms v WHERE v.tenant_id = t.id) ORDER BY id").fetchall()]
    for tenant in ids:
        Q.enqueue(rds, {"kind": job, "tenant_id": tenant})
    return {"job": job, "queued": len(ids), "queued_at": time.time()}


@app.post("/v1/users", dependencies=[Depends(require("manage"))])
def create_user(body: UserIn, tenant: int = Depends(tenant_from_key)):
    try:
        with admin_pool.connection() as c:
            row = c.execute(
                "INSERT INTO users(tenant_id, username, role, password_hash) VALUES (%s,%s,%s,%s) "
                "RETURNING id, tenant_id, username, role",
                (tenant, body.username, body.role, hash_password(body.password)),
            ).fetchone()
            _audit(c, tenant, "api_key", "user_create", {"username": body.username, "role": body.role})
    except Exception as e:
        if "users_username_key" in str(e) or "duplicate key" in str(e):
            raise HTTPException(409, "username already exists")
        raise
    return row


@app.post("/v1/ingest")
def ingest(body: IngestIn, tenant: int = Depends(tenant_from_key)):
    t0 = time.time()
    def write():
        with tenant_tx(tenant) as c:
            if body.vms:
                c.cursor().executemany(
                    "INSERT INTO vms(tenant_id,vm_id,instance_type,env,owner) VALUES (%s,%s,%s,%s,%s) "
                    "ON CONFLICT (tenant_id,vm_id) DO UPDATE SET instance_type=EXCLUDED.instance_type, env=EXCLUDED.env",
                    [(tenant, v.vm_id, v.instance_type, v.env, v.owner) for v in body.vms])
                modelled = [v for v in body.vms if v.profile is not None and v.need_cpu is not None and v.need_mem is not None]
                if modelled:
                    c.cursor().executemany(
                        "INSERT INTO vm_model(tenant_id,vm_id,seed,profile,need_cpu,need_mem,phase) VALUES (%s,%s,%s,%s,%s,%s,%s) "
                        "ON CONFLICT (tenant_id,vm_id) DO UPDATE SET seed=EXCLUDED.seed, profile=EXCLUDED.profile, "
                        "need_cpu=EXCLUDED.need_cpu, need_mem=EXCLUDED.need_mem, phase=EXCLUDED.phase",
                        [(tenant, v.vm_id, v.seed or 0, v.profile, v.need_cpu, v.need_mem, v.phase or 0.0) for v in modelled])
            s = body.samples
            c.execute(
                "INSERT INTO metrics(tenant_id,vm_id,ts,cpu_pct,mem_pct) "
                "SELECT %s, * FROM unnest(%s::text[], %s::timestamptz[], %s::real[], %s::real[]) "
                "ON CONFLICT DO NOTHING",
                (tenant, [x.vm_id for x in s], [x.ts for x in s], [x.cpu for x in s], [x.mem for x in s]))
            # samples for already-finished UTC days (back-fill / late arrival) must be re-rolled by the worker
            c.execute(
                "INSERT INTO metrics_rollup_dirty(tenant_id, day) "
                "SELECT DISTINCT %s, (t AT TIME ZONE 'UTC')::date FROM unnest(%s::timestamptz[]) AS t "
                "WHERE t < date_trunc('day', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC' ON CONFLICT DO NOTHING",
                (tenant, [x.ts for x in s]))
            c.execute("INSERT INTO usage_events(tenant_id,kind,qty) VALUES (%s,'samples',%s)", (tenant, len(s)))
            c.execute("UPDATE tenants SET last_ingest_at = now() WHERE id = %s", (tenant,))

    try:
        db_retry(write)
    except HTTPException:
        raise
    except Exception as e:
        counters["errors"] += 1
        log.error("ingest failed tenant=%s err=%s", tenant, e)
        raise HTTPException(500, "ingest failed, retry later")
    queued = enqueue({"kind": "analyze", "tenant_id": tenant}, throttle_tenant=tenant)
    counters["ingest_requests"] += 1
    counters["ingest_samples"] += len(body.samples)
    INGEST_SAMPLES.inc(len(body.samples))
    try:
        k = f"stats:samples:{int(time.time() // 60)}"
        rds.incrby(k, len(body.samples))
        rds.expire(k, 900)
    except Exception:
        pass
    return {"accepted": len(body.samples), "analysis_queued": queued, "ms": round((time.time() - t0) * 1000, 1), "host": HOST}


@app.post("/v1/whatif", dependencies=[Depends(require("whatif"))])
def whatif(body: WhatIfIn, tenant: int = Depends(tenant_from_key)):
    with tenant_tx(tenant) as c:
        c.execute("INSERT INTO usage_events(tenant_id,kind) VALUES (%s,'whatif')", (tenant,))
    enqueue({"kind": "whatif", "tenant_id": tenant, "strategy": body.strategy})
    return {"queued": True}


@app.get("/v1/findings")
def findings(tenant: int = Depends(tenant_from_key)):
    with tenant_tx(tenant) as c:
        return c.execute("SELECT * FROM findings WHERE tenant_id=%s ORDER BY monthly_cost DESC", (tenant,)).fetchall()


@app.get("/v1/recommendations")
def recommendations(strategy: Optional[str] = None, tenant: int = Depends(tenant_from_key)):
    q = "SELECT * FROM recommendations WHERE tenant_id=%s" + (" AND strategy=%s" if strategy else "") + " ORDER BY monthly_saving DESC"
    with tenant_tx(tenant) as c:
        return c.execute(q, (tenant, strategy) if strategy else (tenant,)).fetchall()


@app.get("/v1/summary")
def summary(tenant: int = Depends(tenant_from_key)):
    with tenant_tx(tenant) as c:
        cls = c.execute("SELECT classification, count(*) n, sum(monthly_cost) cost FROM findings WHERE tenant_id=%s GROUP BY 1", (tenant,)).fetchall()
        rec = c.execute("SELECT strategy, count(*) vms, sum(monthly_saving) saving, avg(perf_risk_pct) risk FROM recommendations WHERE tenant_id=%s GROUP BY 1 ORDER BY 1", (tenant,)).fetchall()
    return {"classification": cls, "strategies": rec}


@app.get("/v1/alerts")
def alerts(limit: int = Query(100, ge=1, le=500), tenant: int = Depends(tenant_from_key)):
    with tenant_tx(tenant) as c:
        return c.execute(
            "SELECT id, kind, severity, message, details, created_at, acknowledged_at FROM alerts "
            "WHERE tenant_id=%s ORDER BY created_at DESC LIMIT %s", (tenant, limit)
        ).fetchall()


@app.get("/v1/usage", dependencies=[Depends(require("billing"))])
def usage(month: Optional[str] = None, tenant: int = Depends(tenant_from_key)):
    now = datetime.now(timezone.utc)
    if month is None:
        month = now.strftime("%Y-%m")
    try:
        start = datetime.strptime(month, "%Y-%m").replace(tzinfo=timezone.utc)
    except ValueError:
        raise HTTPException(400, "month must be YYYY-MM")
    end = start.replace(year=start.year + 1, month=1) if start.month == 12 else start.replace(month=start.month + 1)
    with tenant_tx(tenant) as c:
        trow = c.execute("SELECT plan FROM tenants WHERE id=%s", (tenant,)).fetchone()
        plan = trow["plan"] if trow else "community"
        snaps = c.execute(
            "SELECT effective_date, qty FROM usage_events WHERE tenant_id=%s AND kind='monitored_vms' "
            "AND effective_date >= %s AND effective_date < %s ORDER BY effective_date",
            (tenant, start.date(), end.date()),
        ).fetchall()
        monitored = max((r["qty"] for r in snaps), default=0)
        source = "daily_snapshots"
        if not snaps:
            monitored = int(c.execute("SELECT count(*) AS n FROM vms WHERE tenant_id=%s", (tenant,)).fetchone()["n"])
            source = "current_inventory_fallback"
        runs = int(c.execute(
            "SELECT count(*) AS n FROM usage_events WHERE tenant_id=%s AND kind='whatif' "
            "AND created_at >= %s AND created_at < %s", (tenant, start, end)
        ).fetchone()["n"])
    inv = billing.invoice(plan, monitored, runs).as_dict()
    return {"month": month, "plan": plan, "monitored_vms": monitored, "monitored_vms_source": source,
            "whatif_runs": runs, "daily_snapshots": snaps, "invoice": inv}


def _export_zip(conn, tenant: int) -> bytes:
    queries = {
        "inventory.csv": "SELECT vm_id, instance_type, env, owner FROM vms WHERE tenant_id=%s ORDER BY vm_id",
        "findings.csv": "SELECT vm_id, classification, avg_cpu, p95_cpu, peak_cpu, avg_mem, peak_mem, monthly_cost, analysed_at FROM findings WHERE tenant_id=%s ORDER BY vm_id",
        "recommendations.csv": "SELECT vm_id, strategy, current_type, recommended, monthly_saving, perf_risk_pct FROM recommendations WHERE tenant_id=%s ORDER BY strategy, vm_id",
        "hourly_rollups.csv": "SELECT vm_id, hour, n, min_cpu, avg_cpu, p95_cpu, max_cpu, min_mem, avg_mem, p95_mem, max_mem FROM metrics_hourly WHERE tenant_id=%s ORDER BY vm_id, hour",
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for filename, query in queries.items():
            cur = conn.cursor()
            cur.execute(query, (tenant,))
            sio = io.StringIO()
            w = csv.writer(sio)
            w.writerow([d.name for d in cur.description])
            for row in cur.fetchall():
                w.writerow([row[d.name] for d in cur.description])
            zf.writestr(filename, sio.getvalue())
    return buf.getvalue()


@app.get("/v1/export", dependencies=[Depends(require("export"))])
def export_tenant(tenant: int = Depends(tenant_from_key)):
    with tenant_tx(tenant) as c:
        payload = _export_zip(c, tenant)
        _audit(c, tenant, "api_key", "tenant_export", {"bytes": len(payload)})
    if archive.enabled():
        try:
            archive.store(f"exports/tenant={tenant}/{datetime.now(timezone.utc):%Y%m%dT%H%M%S}.zip", payload)
        except Exception as e:                       # the download must work even if storage is down
            log.warning("export not stored: %s", e)
    return Response(
        content=payload, media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="cloudwaste-tenant-{tenant}.zip"'},
    )


@app.post("/v1/tenant/delete-request", dependencies=[Depends(require("manage"))])
def delete_request(tenant: int = Depends(tenant_from_key)):
    token = secrets.token_urlsafe(24)
    rds.set(f"tenant:delete:{tenant}", token, ex=DELETE_TOKEN_TTL)
    with admin_pool.connection() as c:
        _audit(c, tenant, "api_key", "tenant_delete_request", {})
    return {"confirmation_token": token, "expires_in": DELETE_TOKEN_TTL}


@app.delete("/v1/tenant", dependencies=[Depends(require("manage"))])
def delete_tenant(confirm: str = Query(...), tenant: int = Depends(tenant_from_key)):
    expected = rds.get(f"tenant:delete:{tenant}")
    if not expected or not secrets.compare_digest(expected, confirm):
        raise HTTPException(400, "invalid or expired confirmation token")
    if archive.enabled():
        archive.delete_tenant(tenant)                # stored files first: fail loudly rather than leave them
    with admin_pool.connection() as c:
        with c.transaction():
            audit_id = _audit(c, tenant, "api_key", "tenant_delete", {"tenant_id": tenant})
            for table in ("metrics", "metrics_hourly", "metrics_rollup_dirty", "vm_stats", "findings", "recommendations", "whatif_runs",
                          "job_log", "alerts", "alert_state", "usage_events", "vm_model", "vms", "users"):
                c.execute(f"DELETE FROM {table} WHERE tenant_id = %s", (tenant,))
            c.execute("DELETE FROM tenants WHERE id = %s", (tenant,))
    rds.delete(f"tenant:delete:{tenant}")
    _key_cache.clear()
    return {"deleted": True, "tenant_id": tenant, "confirmation_id": audit_id}


# ---------- web app endpoints (services/api/webapi.py) ----------
from webapi import router as web_router  # noqa: E402  (imports this module's helpers; must come last)

app.include_router(web_router)
