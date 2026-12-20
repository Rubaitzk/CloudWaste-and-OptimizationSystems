-- 0004_stage2_model_whatif.sql - deterministic hidden VM model, tenant timezone, and re-simulated what-if columns.

ALTER TABLE tenants ADD COLUMN IF NOT EXISTS timezone TEXT NOT NULL DEFAULT 'UTC';

CREATE TABLE IF NOT EXISTS vm_model (
  tenant_id INT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  vm_id TEXT NOT NULL,
  seed BIGINT NOT NULL DEFAULT 0,
  profile TEXT NOT NULL,               -- steady | bursty | diurnal | idle
  need_cpu DOUBLE PRECISION NOT NULL,  -- hidden absolute demand, vCPU
  need_mem DOUBLE PRECISION NOT NULL,  -- hidden absolute demand, GB
  phase DOUBLE PRECISION NOT NULL DEFAULT 0,
  PRIMARY KEY (tenant_id, vm_id)
);

ALTER TABLE whatif_runs ADD COLUMN IF NOT EXISTS avg_cpu_p95_before REAL;
ALTER TABLE whatif_runs ADD COLUMN IF NOT EXISTS avg_cpu_p95_after REAL;
ALTER TABLE whatif_runs ADD COLUMN IF NOT EXISTS perf_risk_before_pct REAL;
ALTER TABLE whatif_runs ADD COLUMN IF NOT EXISTS saturated_before_pct REAL;
ALTER TABLE whatif_runs ADD COLUMN IF NOT EXISTS saturated_after_pct REAL;
ALTER TABLE whatif_runs ADD COLUMN IF NOT EXISTS replay_cost_after NUMERIC(10,2);
ALTER TABLE whatif_runs ADD COLUMN IF NOT EXISTS replay_avg_cpu_after REAL;
ALTER TABLE whatif_runs ADD COLUMN IF NOT EXISTS replay_risk_after_pct REAL;
ALTER TABLE whatif_runs ADD COLUMN IF NOT EXISTS simulation_mode TEXT NOT NULL DEFAULT 'replay_fallback';
ALTER TABLE whatif_runs ADD COLUMN IF NOT EXISTS notes TEXT;
