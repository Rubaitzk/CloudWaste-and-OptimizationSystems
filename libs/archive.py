"""Object storage (Amazon S3 in the design; any S3-compatible server here): Parquet archive of raw samples that are about
to be dropped from PostgreSQL, tenant exports and monthly reports. Disabled when S3_ENDPOINT is not set."""
from __future__ import annotations

import io
import os
from datetime import date, datetime, timedelta, timezone

import pandas as pd
from psycopg.rows import tuple_row

BUCKET = os.getenv("S3_BUCKET", "cloudwaste")
ARCHIVE_DAYS = 365                      # Assignment 2 sec. 2.2: 12 further months of raw samples as Parquet
COLUMNS = ["vm_id", "ts", "cpu_pct", "mem_pct"]


def enabled() -> bool:
    return bool(os.getenv("S3_ENDPOINT", "").strip())


def client():
    from minio import Minio
    secure = os.getenv("S3_SECURE", "0") == "1"
    if os.getenv("S3_ACCESS_KEY"):
        c = Minio(os.environ["S3_ENDPOINT"], access_key=os.environ["S3_ACCESS_KEY"],
                  secret_key=os.getenv("S3_SECRET_KEY", ""), secure=secure)
    else:                                   # on AWS the task role supplies the credentials; no stored keys
        from minio.credentials import IamAwsProvider
        c = Minio(os.environ["S3_ENDPOINT"], credentials=IamAwsProvider(), secure=secure, region=os.getenv("AWS_REGION"))
    if not c.bucket_exists(BUCKET):
        c.make_bucket(BUCKET)
    return c


def store(key: str, data: bytes) -> None:
    client().put_object(BUCKET, key, io.BytesIO(data), len(data))


def fetch(key: str) -> bytes:
    r = client().get_object(BUCKET, key)
    try:
        return r.read()
    finally:
        r.close()
        r.release_conn()


def keys(prefix: str) -> list[str]:
    return [o.object_name for o in client().list_objects(BUCKET, prefix=prefix, recursive=True)]


def read_archive(key: str) -> pd.DataFrame:
    return pd.read_parquet(io.BytesIO(fetch(key)))


def archive_day(conn, day: date) -> list[str]:
    """One Parquet file per tenant with that UTC day's raw samples. Raises if anything cannot be stored."""
    start = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    end = start + timedelta(days=1)
    stored = []
    with conn.cursor(row_factory=tuple_row) as cur:
        cur.execute("SELECT DISTINCT tenant_id FROM metrics WHERE ts >= %s AND ts < %s ORDER BY 1", (start, end))
        tenants = [r[0] for r in cur.fetchall()]
    for tenant in tenants:
        with conn.cursor(row_factory=tuple_row) as cur:
            cur.execute("SELECT vm_id, ts, cpu_pct, mem_pct FROM metrics WHERE tenant_id = %s AND ts >= %s AND ts < %s "
                        "ORDER BY vm_id, ts", (tenant, start, end))
            frame = pd.DataFrame(cur.fetchall(), columns=COLUMNS)
        buf = io.BytesIO()
        frame.to_parquet(buf, index=False, compression="zstd")
        key = f"archive/tenant={tenant}/day={day.isoformat()}.parquet"
        store(key, buf.getvalue())
        stored.append(key)
    return stored


def expire(today: date, keep_days: int = ARCHIVE_DAYS) -> int:
    """Delete archive files older than the retention period."""
    cutoff = (today - timedelta(days=keep_days)).isoformat()
    old = [k for k in keys("archive/") if k.rsplit("day=", 1)[-1][:10] < cutoff]
    c = client() if old else None
    for k in old:
        c.remove_object(BUCKET, k)
    return len(old)


def delete_tenant(tenant: int) -> int:
    """Remove every stored object of a tenant (FR11: delete all data)."""
    found = [k for p in (f"archive/tenant={tenant}/", f"exports/tenant={tenant}/", f"reports/tenant={tenant}/") for k in keys(p)]
    c = client() if found else None
    for k in found:
        c.remove_object(BUCKET, k)
    return len(found)
