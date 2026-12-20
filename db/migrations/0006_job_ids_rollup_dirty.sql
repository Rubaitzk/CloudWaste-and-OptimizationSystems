-- Stage 4 evidence: every queued job carries a unique id so the worker-kill test can prove no job is lost.
ALTER TABLE job_log ADD COLUMN IF NOT EXISTS job_id TEXT;
CREATE INDEX IF NOT EXISTS job_log_job_id_idx ON job_log (job_id);

-- Roll-up of late/back-filled samples: ingest records (tenant, finished UTC day) pairs here; the worker re-rolls
-- exactly those pairs into metrics_hourly (the global metrics_rollup_days marker alone would skip them).
CREATE TABLE IF NOT EXISTS metrics_rollup_dirty (
  tenant_id INT NOT NULL,
  day DATE NOT NULL,
  PRIMARY KEY (tenant_id, day)
);
GRANT SELECT, INSERT, UPDATE, DELETE ON metrics_rollup_dirty TO cw_app;
ALTER TABLE metrics_rollup_dirty ENABLE ROW LEVEL SECURITY;
ALTER TABLE metrics_rollup_dirty FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON metrics_rollup_dirty;
CREATE POLICY tenant_isolation ON metrics_rollup_dirty
  USING (tenant_id = nullif(current_setting('app.tenant_id', true), '')::int)
  WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::int);
