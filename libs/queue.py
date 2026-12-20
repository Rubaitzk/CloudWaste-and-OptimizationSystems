"""Redis job queue helpers shared by API and worker (reliable processing lists, heartbeat, requeue, DLQ).

Queue order: producers LPUSH the newest job to `jobs`; workers BLMOVE ... RIGHT LEFT pops the oldest, so processing is
FIFO. A claimed job is atomically moved to `processing:<worker-id>`. On success it is LREM'd; if a worker dies, its
heartbeat expires and the reaper moves the orphan back to `jobs` (with attempts+1) or to `jobs:dead` after 3 failures.
"""
from __future__ import annotations

import json
import time
import uuid

JOBS = "jobs"
DEAD = "jobs:dead"
PROCESSING_PREFIX = "processing:"
HEARTBEAT_PREFIX = "worker:hb:"
MAX_ATTEMPTS = 3


def enqueue(rds, job: dict) -> None:
    job.setdefault("queued_at", time.time())
    job.setdefault("id", uuid.uuid4().hex)
    rds.lpush(JOBS, json.dumps(job, separators=(",", ":")))


def processing_list(worker_id: str) -> str:
    return PROCESSING_PREFIX + worker_id


def heartbeat_key(worker_id: str) -> str:
    return HEARTBEAT_PREFIX + worker_id


def touch_heartbeat(rds, worker_id: str, ttl: int = 30) -> None:
    rds.set(heartbeat_key(worker_id), "1", ex=ttl)


def clear_heartbeat(rds, worker_id: str) -> None:
    try:
        rds.delete(heartbeat_key(worker_id))
    except Exception:
        pass


def claim(rds, worker_id: str, timeout: int = 1):
    return rds.blmove(JOBS, processing_list(worker_id), timeout, "RIGHT", "LEFT")


def ack(rds, worker_id: str, raw: str) -> None:
    rds.lrem(processing_list(worker_id), 1, raw)


def requeue_or_dead(rds, raw: str, reason: str) -> bool:
    """Put a failed/orphaned raw job back in the queue or dead-letter after MAX_ATTEMPTS. Returns True if dead."""
    try:
        job = json.loads(raw)
    except (TypeError, ValueError):
        rds.rpush(DEAD, json.dumps({"raw": raw, "error": "invalid json", "reason": reason, "failed_at": time.time()}))
        return True
    job["attempts"] = int(job.get("attempts", 0)) + 1
    if job["attempts"] >= MAX_ATTEMPTS:
        job["error"] = reason
        job["failed_at"] = time.time()
        rds.rpush(DEAD, json.dumps(job, separators=(",", ":")))
        return True
    job["last_error"] = reason
    job["requeued_at"] = time.time()
    rds.rpush(JOBS, json.dumps(job, separators=(",", ":")))
    return False


# Atomically pop one orphan from a processing list and push it to `jobs` (attempts+1) or `jobs:dead`.
# Running pop+push inside one Lua script means a reaper crash can never lose or duplicate the job.
_REAP_ONE = """
local raw = redis.call('RPOP', KEYS[1])
if not raw then return false end
local ok, job = pcall(cjson.decode, raw)
if not ok or type(job) ~= 'table' then
  redis.call('RPUSH', KEYS[3], cjson.encode({raw=raw, error='invalid json', reason=ARGV[2], failed_at=tonumber(ARGV[3])}))
  return 'dead'
end
job['attempts'] = (tonumber(job['attempts']) or 0) + 1
if job['attempts'] >= tonumber(ARGV[1]) then
  job['error'] = ARGV[2]; job['failed_at'] = tonumber(ARGV[3])
  redis.call('RPUSH', KEYS[3], cjson.encode(job))
  return 'dead'
end
job['last_error'] = ARGV[2]; job['requeued_at'] = tonumber(ARGV[3])
redis.call('RPUSH', KEYS[2], cjson.encode(job))
return 'requeued'
"""


def reap_orphans(rds, max_attempts: int = MAX_ATTEMPTS) -> dict:
    """Requeue/dead-letter jobs in processing lists whose worker heartbeat has expired."""
    requeued = dead = 0
    reap_one = rds.register_script(_REAP_ONE)
    for key in list(rds.scan_iter(match=PROCESSING_PREFIX + "*")):
        worker_id = key[len(PROCESSING_PREFIX):]
        if rds.exists(heartbeat_key(worker_id)):
            continue
        while True:
            res = reap_one(keys=[key, JOBS, DEAD],
                           args=[max_attempts, "worker heartbeat expired (orphaned job)", time.time()])
            if res is None:
                break
            res = res.decode() if isinstance(res, bytes) else res
            if res == "dead":
                dead += 1
            else:
                requeued += 1
    return {"requeued": requeued, "dead": dead, "removed": requeued + dead}


def queue_stats(rds) -> dict:
    processing = 0
    for key in rds.scan_iter(match=PROCESSING_PREFIX + "*"):
        processing += int(rds.llen(key))
    return {"queue_length": int(rds.llen(JOBS)), "processing": processing, "dead": int(rds.llen(DEAD))}
