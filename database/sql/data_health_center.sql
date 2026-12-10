-- Bounded read access from server only; no grants to browser/API roles.
CREATE TABLE IF NOT EXISTS scope3_market_internal.data_health_cycles (
 cycle_id uuid PRIMARY KEY,
 started_at timestamptz NOT NULL DEFAULT now(),
 completed_at timestamptz,
 status text NOT NULL CHECK(status IN ('RUNNING','SUCCESS','PARTIAL','ERROR','UNKNOWN')),
 outcomes jsonb NOT NULL DEFAULT '{}'::jsonb CHECK(jsonb_typeof(outcomes)='object'),
 CHECK(completed_at IS NULL OR completed_at>=started_at)
);
CREATE INDEX IF NOT EXISTS health_cycles_started_idx ON scope3_market_internal.data_health_cycles(started_at DESC);
ALTER TABLE scope3_market_internal.data_health_cycles ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON scope3_market_internal.data_health_cycles FROM PUBLIC,anon,authenticated,service_role;
