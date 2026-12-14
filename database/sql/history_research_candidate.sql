-- Private, immutable research snapshots; no application/public market data changes.
CREATE TABLE scope3_market_internal.history_research_batches (
  batch_id text PRIMARY KEY CHECK (batch_id ~ '^[a-z0-9_-]{1,80}$'),
  kind text NOT NULL CHECK (kind IN ('fiis','stocks','cdi')),
  source text NOT NULL,
  source_digest text NOT NULL CHECK (source_digest ~ '^[0-9a-f]{64}$'),
  row_count integer NOT NULL CHECK (row_count > 0),
  completed_at timestamptz NOT NULL DEFAULT now(),
  publication_allowed boolean NOT NULL DEFAULT false CHECK (publication_allowed = false)
);
CREATE TABLE scope3_market_internal.history_research_rows (
  batch_id text NOT NULL REFERENCES scope3_market_internal.history_research_batches(batch_id),
  cutoff date NOT NULL,
  entity text NOT NULL CHECK (length(entity) BETWEEN 1 AND 80),
  reference_date date NOT NULL,
  delivery_date date NOT NULL,
  version integer NOT NULL CHECK (version > 0),
  source_digest text NOT NULL CHECK (source_digest ~ '^[0-9a-f]{64}$'),
  payload jsonb NOT NULL CHECK (jsonb_typeof(payload)='object'),
  PRIMARY KEY (batch_id,cutoff,entity),
  CHECK (reference_date <= delivery_date AND delivery_date <= cutoff)
);
ALTER TABLE scope3_market_internal.history_research_batches ENABLE ROW LEVEL SECURITY;
ALTER TABLE scope3_market_internal.history_research_rows ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON scope3_market_internal.history_research_batches, scope3_market_internal.history_research_rows FROM PUBLIC, anon, authenticated, service_role;
