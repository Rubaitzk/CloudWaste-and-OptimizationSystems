-- Schema for the Cloud Resource Waste Detection service (multi-tenant, tenant_id on every row)
CREATE TABLE IF NOT EXISTS tenants (
  id SERIAL PRIMARY KEY,
  name TEXT UNIQUE NOT NULL,
  api_key_hash TEXT NOT NULL,
  created_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS price_catalog (
  instance_type TEXT PRIMARY KEY,
  vcpu INT NOT NULL,
  mem_gb INT NOT NULL,
  hourly_usd NUMERIC(8,4) NOT NULL,
  size_rank INT NOT NULL            -- ordering for "one size down"
);
INSERT INTO price_catalog VALUES
  ('m5.large',   2,  8, 0.096, 1),
  ('m5.xlarge',  4, 16, 0.192, 2),
  ('m5.2xlarge', 8, 32, 0.384, 3),
  ('m5.4xlarge',16, 64, 0.768, 4)
ON CONFLICT DO NOTHING;

CREATE TABLE IF NOT EXISTS vms (
  tenant_id INT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  vm_id TEXT NOT NULL,
  instance_type TEXT NOT NULL REFERENCES price_catalog(instance_type),
  env TEXT NOT NULL DEFAULT 'production',     -- production | dev/test
  owner TEXT,
  PRIMARY KEY (tenant_id, vm_id)
);

CREATE TABLE IF NOT EXISTS metrics (
  tenant_id INT NOT NULL,
  vm_id TEXT NOT NULL,
  ts TIMESTAMPTZ NOT NULL,
  cpu_pct REAL NOT NULL,
  mem_pct REAL NOT NULL,
  PRIMARY KEY (tenant_id, vm_id, ts)          -- idempotent retries (de-duplication)
);
CREATE INDEX IF NOT EXISTS metrics_ts_idx ON metrics (tenant_id, ts);

CREATE TABLE IF NOT EXISTS findings (
  tenant_id INT NOT NULL,
  vm_id TEXT NOT NULL,
  classification TEXT NOT NULL,               -- idle | over-provisioned | under-provisioned | right-sized
  avg_cpu REAL, p95_cpu REAL, peak_cpu REAL, avg_mem REAL, peak_mem REAL,
  monthly_cost NUMERIC(10,2),
  analysed_at TIMESTAMPTZ DEFAULT now(),
  PRIMARY KEY (tenant_id, vm_id)
);

CREATE TABLE IF NOT EXISTS recommendations (
  tenant_id INT NOT NULL,
  vm_id TEXT NOT NULL,
  strategy TEXT NOT NULL,                     -- S1 | S2 | S3
  current_type TEXT NOT NULL,
  recommended TEXT NOT NULL,                  -- instance type, or 'schedule-off'
  monthly_saving NUMERIC(10,2) NOT NULL,
  perf_risk_pct REAL NOT NULL,                -- % samples with after-change utilisation > 85%
  PRIMARY KEY (tenant_id, vm_id, strategy)
);

CREATE TABLE IF NOT EXISTS whatif_runs (
  id SERIAL PRIMARY KEY,
  tenant_id INT NOT NULL,
  strategy TEXT NOT NULL,
  cost_before NUMERIC(10,2), cost_after NUMERIC(10,2),
  avg_cpu_before REAL, avg_cpu_after REAL,
  perf_risk_after_pct REAL,
  vms_changed INT,
  duration_ms INT,
  created_at TIMESTAMPTZ DEFAULT now()
);

-- Every job a worker runs: used as evidence for job completion time / throughput
CREATE TABLE IF NOT EXISTS job_log (
  id SERIAL PRIMARY KEY,
  tenant_id INT, kind TEXT, status TEXT,
  queued_at TIMESTAMPTZ, started_at TIMESTAMPTZ DEFAULT now(), finished_at TIMESTAMPTZ,
  duration_ms INT, vms INT, worker TEXT, note TEXT
);

-- Billing meter (FR10)
CREATE TABLE IF NOT EXISTS usage_events (
  id SERIAL PRIMARY KEY,
  tenant_id INT NOT NULL, kind TEXT NOT NULL, qty INT NOT NULL DEFAULT 1,
  created_at TIMESTAMPTZ DEFAULT now()
);
