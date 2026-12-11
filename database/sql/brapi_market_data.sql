-- Internal BRAPI cache and conservative shared request ledger.
CREATE TABLE IF NOT EXISTS scope3_market_internal.brapi_refresh_state (
 singleton boolean PRIMARY KEY DEFAULT true CHECK(singleton),
 next_request_at timestamptz NOT NULL DEFAULT '-infinity',
 paused_until timestamptz NOT NULL DEFAULT '-infinity',
 last_list_attempt timestamptz,
 last_list_success timestamptz,
 list_count integer NOT NULL DEFAULT 0,
 last_status text NOT NULL DEFAULT 'NEW'
);
INSERT INTO scope3_market_internal.brapi_refresh_state(singleton) VALUES(true) ON CONFLICT DO NOTHING;
CREATE TABLE IF NOT EXISTS scope3_market_internal.brapi_request_ledger (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 attempted_at timestamptz NOT NULL,
 endpoint text NOT NULL CHECK(endpoint IN ('LIST','QUOTE')),
 ticker text,
 outcome text NOT NULL DEFAULT 'RESERVED'
);
CREATE INDEX IF NOT EXISTS brapi_ledger_attempt_idx ON scope3_market_internal.brapi_request_ledger(attempted_at);
CREATE TABLE IF NOT EXISTS scope3_market_internal.brapi_market_cache (
 ticker text PRIMARY KEY,
 subtype text NOT NULL,
 listed_price numeric CHECK(listed_price>0),
 listed_volume numeric CHECK(listed_volume>=0),
 fetched_at timestamptz NOT NULL,
 last_attempt timestamptz,
 next_attempt timestamptz,
 failures integer NOT NULL DEFAULT 0 CHECK(failures>=0),
 quote_price numeric CHECK(quote_price>0),
 quote_as_of timestamptz,
 quote_fetched_at timestamptz,
 publication_allowed boolean NOT NULL DEFAULT false CHECK(NOT publication_allowed),
 CHECK((quote_price IS NULL)=(quote_as_of IS NULL)),
 CHECK((quote_price IS NULL)=(quote_fetched_at IS NULL)),
 CHECK(quote_as_of<=quote_fetched_at)
);
CREATE OR REPLACE VIEW scope3_market_internal.brapi_cache_health WITH(security_invoker=true) AS
 SELECT ticker,subtype,listed_price,fetched_at AS list_fetched_at,
 NULL::timestamptz AS list_price_as_of,quote_price,quote_as_of,quote_fetched_at,
 extract(epoch FROM (now()-quote_as_of))/60 AS quote_age_minutes,
 CASE WHEN quote_as_of IS NULL THEN 'UNKNOWN' WHEN quote_as_of>=now()-interval '60 minutes'
 THEN 'RECENT_TIMESTAMP' ELSE 'AGED_TIMESTAMP' END AS quote_status,
 last_attempt,next_attempt,failures,false AS publication_allowed
 FROM scope3_market_internal.brapi_market_cache;
ALTER TABLE scope3_market_internal.brapi_refresh_state ENABLE ROW LEVEL SECURITY;
ALTER TABLE scope3_market_internal.brapi_request_ledger ENABLE ROW LEVEL SECURITY;
ALTER TABLE scope3_market_internal.brapi_market_cache ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON scope3_market_internal.brapi_refresh_state,scope3_market_internal.brapi_request_ledger,
 scope3_market_internal.brapi_market_cache,scope3_market_internal.brapi_cache_health FROM PUBLIC,anon,authenticated,service_role;
REVOKE ALL ON SEQUENCE scope3_market_internal.brapi_request_ledger_id_seq FROM PUBLIC,anon,authenticated,service_role;
