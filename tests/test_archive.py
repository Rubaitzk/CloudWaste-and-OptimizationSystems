"""Parquet archive before raw data is dropped, and the nightly schedule (integration: Postgres + object storage)."""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

import psycopg
import pytest

from db.maintenance import drop_old_partitions, ensure_metrics_partitions
from libs import archive

pytestmark = pytest.mark.integration


@pytest.fixture
def storage(monkeypatch):
    monkeypatch.setenv("S3_ENDPOINT", os.getenv("S3_TEST_ENDPOINT", "127.0.0.1:8333"))
    monkeypatch.setenv("S3_ACCESS_KEY", os.getenv("S3_ACCESS_KEY", "cloudwaste"))
    monkeypatch.setenv("S3_SECRET_KEY", os.getenv("S3_SECRET_KEY", "change-me-storage"))
    try:
        archive.client()
    except Exception as e:
        pytest.skip(f"object storage not reachable: {e}")


def _old_day(conn) -> tuple[int, datetime]:
    day = (datetime.now(timezone.utc) - timedelta(days=45)).replace(hour=12, minute=0, second=0, microsecond=0)
    ensure_metrics_partitions(conn, day.date(), day.date())
    tid = conn.execute("INSERT INTO tenants(name, api_key_hash) VALUES ('arch-t', 'x-arch') "
                       "ON CONFLICT (name) DO UPDATE SET name = EXCLUDED.name RETURNING id").fetchone()[0]
    conn.execute("INSERT INTO metrics(tenant_id, vm_id, ts, cpu_pct, mem_pct) VALUES (%s,'vm-1',%s,12.5,40) "
                 "ON CONFLICT DO NOTHING", (tid, day))
    conn.execute("INSERT INTO metrics_rollup_days(day) VALUES (%s) ON CONFLICT DO NOTHING", (day.date(),))
    return tid, day


def test_raw_day_is_archived_before_it_is_dropped(test_db_url, storage):
    with psycopg.connect(test_db_url, autocommit=True) as c:
        tid, day = _old_day(c)
        dropped = drop_old_partitions(c, retention_days=30, archive=archive.archive_day)
    assert f"metrics_{day:%Y%m%d}" in dropped
    frame = archive.read_archive(f"archive/tenant={tid}/day={day.date().isoformat()}.parquet")
    assert list(frame.vm_id) == ["vm-1"] and float(frame.cpu_pct.iloc[0]) == 12.5
    assert archive.delete_tenant(tid) >= 1 and archive.keys(f"archive/tenant={tid}/") == []


def test_nothing_is_dropped_when_archiving_fails(test_db_url):
    def broken(conn, day):
        raise OSError("storage is down")

    with psycopg.connect(test_db_url, autocommit=True) as c:
        _, day = _old_day(c)
        with pytest.raises(OSError):
            drop_old_partitions(c, retention_days=30, archive=broken)
        assert c.execute("SELECT to_regclass(%s)", (f"metrics_{day:%Y%m%d}",)).fetchone()[0] is not None
        c.execute(f"DROP TABLE metrics_{day:%Y%m%d}")          # leave the shared test database as found
