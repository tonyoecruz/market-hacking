CREATE TABLE IF NOT EXISTS scope3_market_internal.sec_ncen_history (
 accession text NOT NULL CHECK(accession ~ '^[0-9]{10}-[0-9]{2}-[0-9]{6}$'),
 series_id text NOT NULL CHECK(series_id ~ '^S[0-9]+$'),
 is_etf boolean, filing_date date NOT NULL, report_date date NOT NULL,
 source_digest text NOT NULL CHECK(source_digest ~ '^[0-9a-f]{64}$'),
 PRIMARY KEY(accession,series_id), CHECK(filing_date>=report_date)
);
CREATE TABLE IF NOT EXISTS scope3_market_internal.financial_reference_rates (
 series text NOT NULL, observation_date date NOT NULL,
 value numeric NOT NULL CHECK(value > -100 AND value <= 100),
 unit text NOT NULL, source_digest text NOT NULL CHECK(source_digest ~ '^[0-9a-f]{64}$'),
 PRIMARY KEY(series,observation_date,source_digest),
 CHECK((series IN ('SGS11','SGS12') AND unit='percent_daily') OR (series='DGS3MO' AND unit='percent_annual'))
);
ALTER TABLE scope3_market_internal.sec_ncen_history ENABLE ROW LEVEL SECURITY;
ALTER TABLE scope3_market_internal.financial_reference_rates ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON scope3_market_internal.sec_ncen_history,scope3_market_internal.financial_reference_rates FROM PUBLIC,anon,authenticated,service_role;
