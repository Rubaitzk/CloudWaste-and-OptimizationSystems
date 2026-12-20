-- Web app support (2026-12-21): per-VM statistics for the live savings sandbox, custom what-if runs, display names.
CREATE TABLE IF NOT EXISTS vm_stats (
  tenant_id INT NOT NULL,
  vm_id TEXT NOT NULL,
  instance_type TEXT NOT NULL,
  env TEXT,
  n INT, days REAL,
  avg_cpu REAL, p95_cpu REAL, p99_cpu REAL, peak_cpu REAL,
  avg_mem REAL, p95_mem REAL, p99_mem REAL, peak_mem REAL,
  pct_sat REAL, off_avg REAL, off_peak REAL, off_busy_pct REAL,
  cpu_q REAL[] NOT NULL,           -- 21 quantiles (0, 5, ..., 100 %) of cpu_pct over the analysis window
  mem_q REAL[] NOT NULL,
  analysed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (tenant_id, vm_id)
);
GRANT SELECT, INSERT, UPDATE, DELETE ON vm_stats TO cw_app;
ALTER TABLE vm_stats ENABLE ROW LEVEL SECURITY;
ALTER TABLE vm_stats FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON vm_stats;
CREATE POLICY tenant_isolation ON vm_stats
  USING (tenant_id = nullif(current_setting('app.tenant_id', true), '')::int)
  WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::int);

ALTER TABLE whatif_runs ADD COLUMN IF NOT EXISTS config JSONB;
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS display_name TEXT;
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS created_via TEXT NOT NULL DEFAULT 'admin';
