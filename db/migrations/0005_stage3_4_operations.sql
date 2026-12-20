-- 0005_stage3_4_operations.sql - dashboard users/roles, alerts, audit, metering, tenant deletion support and RLS.

ALTER TABLE tenants ADD COLUMN IF NOT EXISTS plan TEXT NOT NULL DEFAULT 'community';
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS last_ingest_at TIMESTAMPTZ;
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'tenants_plan_check') THEN
    ALTER TABLE tenants ADD CONSTRAINT tenants_plan_check
      CHECK (plan IN ('community', 'starter', 'growth', 'enterprise'));
  END IF;
END $$;

CREATE TABLE IF NOT EXISTS users (
  id SERIAL PRIMARY KEY,
  tenant_id INT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  username TEXT UNIQUE NOT NULL,
  role TEXT NOT NULL CHECK (role IN ('viewer', 'analyst', 'admin', 'billing')),
  password_hash TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS users_tenant_idx ON users (tenant_id);

CREATE TABLE IF NOT EXISTS alerts (
  id BIGSERIAL PRIMARY KEY,
  tenant_id INT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  kind TEXT NOT NULL,                         -- collector_silent | new_waste
  severity TEXT NOT NULL DEFAULT 'warning',
  message TEXT NOT NULL,
  dedupe_key TEXT NOT NULL,
  details JSONB,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  acknowledged_at TIMESTAMPTZ,
  UNIQUE (tenant_id, kind, dedupe_key)
);

CREATE TABLE IF NOT EXISTS alert_state (
  tenant_id INT PRIMARY KEY REFERENCES tenants(id) ON DELETE CASCADE,
  last_analysis_at TIMESTAMPTZ,
  last_waste_vms INT NOT NULL DEFAULT 0,
  last_waste_cost NUMERIC(12,2) NOT NULL DEFAULT 0,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS audit_log (
  id BIGSERIAL PRIMARY KEY,
  tenant_id INT,
  actor TEXT NOT NULL,
  action TEXT NOT NULL,
  detail JSONB,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS audit_log_tenant_created ON audit_log (tenant_id, created_at DESC);

ALTER TABLE usage_events ADD COLUMN IF NOT EXISTS effective_date DATE;
CREATE UNIQUE INDEX IF NOT EXISTS usage_events_monitored_vm_day_uq
  ON usage_events (tenant_id, effective_date) WHERE kind = 'monitored_vms';
CREATE INDEX IF NOT EXISTS usage_events_tenant_month ON usage_events (tenant_id, created_at);

ALTER TABLE job_log ADD COLUMN IF NOT EXISTS attempts INT NOT NULL DEFAULT 1;

-- Application role: non-superuser, subject to row-level security.
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'cw_app') THEN
    CREATE ROLE cw_app NOLOGIN;
  END IF;
END $$;

GRANT USAGE ON SCHEMA public TO cw_app;
GRANT SELECT ON price_catalog TO cw_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON
  tenants, vms, vm_model, findings, recommendations, whatif_runs, job_log, usage_events,
  metrics, metrics_hourly, users, alerts, alert_state, audit_log
TO cw_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO cw_app;

ALTER TABLE tenants ENABLE ROW LEVEL SECURITY;
ALTER TABLE tenants FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_self ON tenants;
CREATE POLICY tenant_self ON tenants
  USING (id = nullif(current_setting('app.tenant_id', true), '')::int)
  WITH CHECK (id = nullif(current_setting('app.tenant_id', true), '')::int);

DO $$
DECLARE
  tbl TEXT;
BEGIN
  FOREACH tbl IN ARRAY ARRAY[
    'vms', 'vm_model', 'findings', 'recommendations', 'whatif_runs', 'job_log', 'usage_events',
    'metrics_hourly', 'users', 'alerts', 'alert_state', 'audit_log'
  ] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', tbl);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', tbl);
    EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', tbl);
    EXECUTE format(
      'CREATE POLICY tenant_isolation ON %I USING '
      '(tenant_id = nullif(current_setting(''app.tenant_id'', true), '''')::int) WITH CHECK '
      '(tenant_id = nullif(current_setting(''app.tenant_id'', true), '''')::int)', tbl);
  END LOOP;
END $$;

-- Partitioned metrics: policy on the parent; app role has no grants on child partitions (direct access is denied).
ALTER TABLE metrics ENABLE ROW LEVEL SECURITY;
ALTER TABLE metrics FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON metrics;
CREATE POLICY tenant_isolation ON metrics
  USING (tenant_id = nullif(current_setting('app.tenant_id', true), '')::int)
  WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::int);
