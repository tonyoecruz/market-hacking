CREATE TABLE IF NOT EXISTS scope3_market_internal.bcb_annualized_reference_evidence (
 series text NOT NULL CHECK(series IN ('SGS1178','SGS4389')),
 observation_date date NOT NULL,
 value numeric NOT NULL CHECK(value > -100 AND value <= 100),
 unit text NOT NULL CHECK(unit='percent_annual'),
 source_digest text NOT NULL CHECK(source_digest ~ '^[0-9a-f]{64}$'),
 PRIMARY KEY(series,observation_date,source_digest)
);
ALTER TABLE scope3_market_internal.bcb_annualized_reference_evidence ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON scope3_market_internal.bcb_annualized_reference_evidence FROM PUBLIC,anon,authenticated,service_role;
