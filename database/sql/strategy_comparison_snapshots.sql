CREATE TABLE IF NOT EXISTS scope3_market_internal.strategy_comparison_snapshots (
 kind text NOT NULL CHECK(kind IN ('stocks','fiis','etfs')),
 period_end date NOT NULL,
 source_digest text NOT NULL CHECK(source_digest ~ '^[a-f0-9]{64}$'),
 computed_at timestamptz NOT NULL DEFAULT now(),
 payload jsonb NOT NULL CHECK(jsonb_typeof(payload)='object' AND payload->>'status'='EXPLORATORY_ONLY' AND payload->>'publication_allowed'='false'),
 PRIMARY KEY(kind,period_end)
);
ALTER TABLE scope3_market_internal.strategy_comparison_snapshots ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON scope3_market_internal.strategy_comparison_snapshots FROM PUBLIC,anon,authenticated,service_role;