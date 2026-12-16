CREATE TABLE IF NOT EXISTS scope3_market_internal.bolsai_cycles (
 id uuid PRIMARY KEY, quota_day date NOT NULL, local_day date NOT NULL,
 mode text NOT NULL CHECK (mode IN ('AUTO','MANUAL')),
 started_at timestamptz NOT NULL DEFAULT now(), finished_at timestamptz,
 reserved integer NOT NULL CHECK (reserved BETWEEN 0 AND 200),
 attempted integer NOT NULL DEFAULT 0 CHECK (attempted BETWEEN 0 AND 200),
 updated integer NOT NULL DEFAULT 0 CHECK (updated BETWEEN 0 AND 200),
 status text NOT NULL CHECK (status IN ('RUNNING','SUCCESS','PARTIAL','RATE_LIMIT','AUTH_ERROR','FAILED')),
 coverage jsonb NOT NULL DEFAULT '{}'::jsonb,
 CHECK (attempted<=reserved AND updated<=attempted)
);
ALTER TABLE scope3_market_internal.bolsai_cycles ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON scope3_market_internal.bolsai_cycles FROM PUBLIC, anon, authenticated, service_role;
CREATE INDEX IF NOT EXISTS bolsai_cycles_quota_idx ON scope3_market_internal.bolsai_cycles(quota_day);
CREATE TABLE IF NOT EXISTS scope3_market_internal.bolsai_quote_cache (
 asset_type text NOT NULL CHECK(asset_type IN ('stocks','fiis','etfs')),
 ticker text NOT NULL, trade_date date NOT NULL, close numeric NOT NULL CHECK(close>0),
 fetched_at timestamptz NOT NULL, source_digest text NOT NULL,
 PRIMARY KEY(asset_type,ticker)
);
ALTER TABLE scope3_market_internal.bolsai_quote_cache ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON scope3_market_internal.bolsai_quote_cache FROM PUBLIC, anon, authenticated, service_role;