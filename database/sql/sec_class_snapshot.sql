CREATE TABLE IF NOT EXISTS scope3_market_internal.sec_class_snapshot (
 series_id text NOT NULL CHECK(series_id ~ '^S[0-9]+$'),
 class_id text NOT NULL CHECK(class_id ~ '^C[0-9]+$'),
 ticker text NOT NULL CHECK(ticker ~ '^[A-Z][A-Z0-9.-]{0,14}$'),
 observed_on date NOT NULL,
 source_digest text NOT NULL CHECK(source_digest ~ '^[0-9a-f]{64}$'),
 etf_verified boolean NOT NULL DEFAULT false CHECK(NOT etf_verified),
 PRIMARY KEY(series_id,class_id,observed_on)
);
ALTER TABLE scope3_market_internal.sec_class_snapshot ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON scope3_market_internal.sec_class_snapshot FROM PUBLIC,anon,authenticated,service_role;