-- 0002_metrics_partitioned.sql - daily RANGE-partitioned `metrics` table on ts (UTC days).
--
-- Upgrade path (two backward-compatible steps in one migration): a pre-0002 plain `metrics` table (if any) is renamed
-- to `metrics_legacy`, the new partitioned table + default partition are created, legacy rows are copied over, and the
-- legacy table is dropped only after the copy. Fresh DBs (docker compose down -v) skip the legacy branch entirely.

DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
             WHERE n.nspname = 'public' AND c.relname = 'metrics' AND c.relkind = 'r') THEN
    ALTER TABLE public.metrics RENAME TO metrics_legacy;
    IF EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
               WHERE n.nspname = 'public' AND c.relname = 'metrics_ts_idx') THEN
      ALTER INDEX public.metrics_ts_idx RENAME TO metrics_legacy_ts_idx;
    END IF;
    -- the legacy primary key is named metrics_pkey; rename it so the new table can use that name
    IF EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'metrics_pkey' AND conrelid = 'public.metrics_legacy'::regclass) THEN
      ALTER TABLE public.metrics_legacy RENAME CONSTRAINT metrics_pkey TO metrics_legacy_pkey;
    END IF;
  END IF;
END $$;

CREATE TABLE IF NOT EXISTS metrics (
  tenant_id INT NOT NULL,
  vm_id TEXT NOT NULL,
  ts TIMESTAMPTZ NOT NULL,
  cpu_pct REAL NOT NULL,
  mem_pct REAL NOT NULL,
  PRIMARY KEY (tenant_id, vm_id, ts)          -- idempotent retries (de-duplication); includes the partition key
) PARTITION BY RANGE (ts);

-- safety net: rows whose UTC day has no partition yet land here instead of failing
CREATE TABLE IF NOT EXISTS metrics_default PARTITION OF metrics DEFAULT;

DO $$
BEGIN
  IF to_regclass('public.metrics_legacy') IS NOT NULL THEN
    INSERT INTO metrics (tenant_id, vm_id, ts, cpu_pct, mem_pct)
    SELECT tenant_id, vm_id, ts, cpu_pct, mem_pct FROM metrics_legacy
    ON CONFLICT DO NOTHING;
    DROP TABLE metrics_legacy;
  END IF;
END $$;

CREATE INDEX IF NOT EXISTS metrics_ts_idx ON metrics (tenant_id, ts);
