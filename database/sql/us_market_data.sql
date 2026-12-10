-- SEC company and fund registry; no assumption that every fund is an ETF.
CREATE TABLE IF NOT EXISTS scope3_market_internal.us_sec_identity (
 registry text NOT NULL CHECK(registry IN ('COMPANY','FUND')),
 ticker text NOT NULL,cik text NOT NULL CHECK(cik ~ '^[0-9]{10}$'),
 payload jsonb NOT NULL, last_seen_at timestamptz NOT NULL,
 last_attempt_at timestamptz, last_success_at timestamptz,
 PRIMARY KEY(registry,ticker)
);
CREATE TABLE IF NOT EXISTS scope3_market_internal.us_sec_fundamentals (
 cik text PRIMARY KEY CHECK(cik ~ '^[0-9]{10}$'),
 reference_date date NOT NULL, knowledge_date date NOT NULL,
 payload jsonb NOT NULL CHECK(jsonb_typeof(payload)='object'),
 publication_allowed boolean NOT NULL DEFAULT false CHECK(NOT publication_allowed)
);
CREATE TABLE IF NOT EXISTS scope3_market_internal.us_authorized_market_history (
 provider text NOT NULL, security_id text NOT NULL, ticker text NOT NULL,
 session_date date NOT NULL, price numeric NOT NULL CHECK(price>0),
 payload jsonb NOT NULL, dy_ttm numeric CHECK(dy_ttm>=0),
 publication_allowed boolean NOT NULL DEFAULT false CHECK(NOT publication_allowed),
 PRIMARY KEY(provider,security_id,session_date)
);
ALTER TABLE scope3_market_internal.us_sec_identity ENABLE ROW LEVEL SECURITY;
ALTER TABLE scope3_market_internal.us_sec_fundamentals ENABLE ROW LEVEL SECURITY;
ALTER TABLE scope3_market_internal.us_authorized_market_history ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON scope3_market_internal.us_sec_identity,scope3_market_internal.us_sec_fundamentals,scope3_market_internal.us_authorized_market_history FROM PUBLIC,anon,authenticated,service_role;
