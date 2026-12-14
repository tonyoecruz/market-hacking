-- Retrospective accounting observations, NOT historical as-of snapshots.
-- Source has no delivery date or version; never infer them from reference date.
CREATE TABLE scope3_market_internal.history_etf_observations (
  batch_id text NOT NULL CHECK (batch_id ~ '^[a-z0-9_-]{1,80}$'),
  entity text NOT NULL CHECK (entity ~ '^[0-9]{14}$'),
  reference_date date NOT NULL,
  observed_at timestamptz NOT NULL DEFAULT now(),
  source_digest text NOT NULL CHECK (source_digest ~ '^[0-9a-f]{64}$'),
  payload jsonb NOT NULL CHECK (jsonb_typeof(payload)='object'),
  publication_allowed boolean NOT NULL DEFAULT false CHECK (NOT publication_allowed),
  PRIMARY KEY(batch_id,entity,reference_date)
);
ALTER TABLE scope3_market_internal.history_etf_observations ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON scope3_market_internal.history_etf_observations FROM PUBLIC, anon, authenticated, service_role;
