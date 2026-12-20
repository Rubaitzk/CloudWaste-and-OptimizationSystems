"""Ingestion + query API (FastAPI). Stateless: scale with `docker compose up --scale api=N`."""
import hashlib, json, logging, os, secrets, socket, time
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Optional

import redis
from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

DB_URL = os.getenv("DATABASE_URL", "postgresql://cloudwaste:change-me@localhost:5432/cloudwaste")
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
ADMIN_TOKEN = os.getenv("ADMIN_TOKEN", "change-this-admin-token")
MIN_INTERVAL = int(os.getenv("ANALYSIS_MIN_INTERVAL", "60"))
VERSION = os.getenv("APP_VERSION", "1.0")
HOST = socket.gethostname()

logging.basicConfig(level=logging.INFO, format='{"t":"%(asctime)s","lvl":"%(levelname)s","host":"' + HOST + '","msg":"%(message)s"}')
log = logging.getLogger("api")

pool: ConnectionPool
rds: redis.Redis
counters = {"ingest_requests": 0, "ingest_samples": 0, "errors": 0}
_key_cache: dict[str, int] = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    global pool, rds
    pool = ConnectionPool(DB_URL, min_size=1, max_size=int(os.getenv("DB_POOL_MAX", "10")), kwargs={"row_factory": dict_row}, open=False)
    pool.open(wait=True, timeout=60)
    rds = redis.Redis.from_url(REDIS_URL, decode_responses=True)
    with pool.connection() as c:                      # several replicas may start at once -> advisory lock
        c.execute("SELECT pg_advisory_lock(424242)")
        c.execute(open(os.path.join(os.path.dirname(__file__), "schema.sql")).read())
        c.execute("SELECT pg_advisory_unlock(424242)")
    log.info("api started version=%s", VERSION)
    yield
    pool.close()


app = FastAPI(title="Cloud Resource Waste Detection API", version=VERSION, lifespan=lifespan)


# ---------- auth ----------
def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def tenant_from_key(x_api_key: str = Header(...)) -> int:
    h = _hash(x_api_key)
    if h in _key_cache:
        return _key_cache[h]
    with pool.connection() as c:
        row = c.execute("SELECT id FROM tenants WHERE api_key_hash=%s", (h,)).fetchone()
    if not row:
        raise HTTPException(401, "invalid API key")
    _key_cache[h] = row["id"]
    return row["id"]


def admin_only(x_admin_token: str = Header(...)):
    if not secrets.compare_digest(x_admin_token, ADMIN_TOKEN):
        raise HTTPException(403, "bad admin token")


# ---------- models ----------
class VmIn(BaseModel):
    vm_id: str
    instance_type: str
    env: str = "production"
    owner: Optional[str] = None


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


def enqueue(job: dict, throttle_tenant: Optional[int] = None) -> bool:
    if throttle_tenant is not None:
        if not rds.set(f"analyze_lock:{throttle_tenant}", 1, nx=True, ex=MIN_INTERVAL):
            return False
    job["queued_at"] = time.time()
    rds.rpush("jobs", json.dumps(job))
    return True


# ---------- endpoints ----------
@app.get("/health")
def health():
    try:
        with pool.connection() as c:
            c.execute("SELECT 1")
        rds.ping()
    except Exception as e:                              # load balancer removes unhealthy replicas
        raise HTTPException(503, f"unhealthy: {e}")
    return {"status": "ok", "host": HOST, "version": VERSION}


@app.get("/stats")
def stats():
    return {"host": HOST, "version": VERSION, "queue_length": rds.llen("jobs"), **counters}


@app.post("/v1/admin/tenants", dependencies=[Depends(admin_only)])
def create_tenant(name: str):
    """Create tenant (or rotate its key). The key is returned ONCE and only its hash is stored."""
    key = "cw_" + secrets.token_urlsafe(24)
    with pool.connection() as c:
        row = c.execute(
            "INSERT INTO tenants(name, api_key_hash) VALUES (%s,%s) "
            "ON CONFLICT (name) DO UPDATE SET api_key_hash=EXCLUDED.api_key_hash RETURNING id",
            (name, _hash(key))).fetchone()
    _key_cache.clear()
    return {"tenant_id": row["id"], "name": name, "api_key": key}


@app.post("/v1/ingest")
def ingest(body: IngestIn, tenant: int = Depends(tenant_from_key)):
    t0 = time.time()
    try:
        with pool.connection() as c:
            if body.vms:
                c.cursor().executemany(
                    "INSERT INTO vms(tenant_id,vm_id,instance_type,env,owner) VALUES (%s,%s,%s,%s,%s) "
                    "ON CONFLICT (tenant_id,vm_id) DO UPDATE SET instance_type=EXCLUDED.instance_type, env=EXCLUDED.env",
                    [(tenant, v.vm_id, v.instance_type, v.env, v.owner) for v in body.vms])
            s = body.samples
            c.execute(
                "INSERT INTO metrics(tenant_id,vm_id,ts,cpu_pct,mem_pct) "
                "SELECT %s, * FROM unnest(%s::text[], %s::timestamptz[], %s::real[], %s::real[]) "
                "ON CONFLICT DO NOTHING",
                (tenant, [x.vm_id for x in s], [x.ts for x in s], [x.cpu for x in s], [x.mem for x in s]))
            c.execute("INSERT INTO usage_events(tenant_id,kind,qty) VALUES (%s,'samples',%s)", (tenant, len(s)))
    except HTTPException:
        raise
    except Exception as e:
        counters["errors"] += 1
        log.error("ingest failed tenant=%s err=%s", tenant, e)
        raise HTTPException(500, "ingest failed, retry later")
    queued = enqueue({"kind": "analyze", "tenant_id": tenant}, throttle_tenant=tenant)
    counters["ingest_requests"] += 1
    counters["ingest_samples"] += len(body.samples)
    return {"accepted": len(body.samples), "analysis_queued": queued, "ms": round((time.time() - t0) * 1000, 1), "host": HOST}


@app.post("/v1/whatif")
def whatif(body: WhatIfIn, tenant: int = Depends(tenant_from_key)):
    enqueue({"kind": "whatif", "tenant_id": tenant, "strategy": body.strategy})
    with pool.connection() as c:
        c.execute("INSERT INTO usage_events(tenant_id,kind) VALUES (%s,'whatif')", (tenant,))
    return {"queued": True}


@app.get("/v1/findings")
def findings(tenant: int = Depends(tenant_from_key)):
    with pool.connection() as c:
        return c.execute("SELECT * FROM findings WHERE tenant_id=%s ORDER BY monthly_cost DESC", (tenant,)).fetchall()


@app.get("/v1/recommendations")
def recommendations(strategy: Optional[str] = None, tenant: int = Depends(tenant_from_key)):
    q = "SELECT * FROM recommendations WHERE tenant_id=%s" + (" AND strategy=%s" if strategy else "") + " ORDER BY monthly_saving DESC"
    with pool.connection() as c:
        return c.execute(q, (tenant, strategy) if strategy else (tenant,)).fetchall()


@app.get("/v1/summary")
def summary(tenant: int = Depends(tenant_from_key)):
    with pool.connection() as c:
        cls = c.execute("SELECT classification, count(*) n, sum(monthly_cost) cost FROM findings WHERE tenant_id=%s GROUP BY 1", (tenant,)).fetchall()
        rec = c.execute("SELECT strategy, count(*) vms, sum(monthly_saving) saving, avg(perf_risk_pct) risk FROM recommendations WHERE tenant_id=%s GROUP BY 1 ORDER BY 1", (tenant,)).fetchall()
    return {"classification": cls, "strategies": rec}
