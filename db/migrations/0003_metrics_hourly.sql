-- 0003_metrics_hourly.sql - hourly roll-ups of raw metrics (for the dashboard and long-range views) + roll-up bookkeeping.

CREATE TABLE IF NOT EXISTS metrics_hourly (
  tenant_id INT NOT NULL,
  vm_id TEXT NOT NULL,
  hour TIMESTAMPTZ NOT NULL,                  -- UTC hour start
  n INT NOT NULL,
  min_cpu REAL, avg_cpu REAL, p95_cpu REAL, max_cpu REAL,
  min_mem REAL, avg_mem REAL, p95_mem REAL, max_mem REAL,
  PRIMARY KEY (tenant_id, vm_id, hour)
);

-- one row per UTC day whose raw rows have been rolled up into metrics_hourly (gates retention/drop of raw partitions)
CREATE TABLE IF NOT EXISTS metrics_rollup_days (
  day DATE PRIMARY KEY,
  rolled_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
