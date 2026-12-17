CREATE TABLE IF NOT EXISTS scope3_market_internal.cvm_fii_property_history (
 cnpj text NOT NULL CHECK(cnpj ~ '^[0-9]{14}$'), isin text NOT NULL CHECK(isin ~ '^[A-Z0-9]{12}$'), reference_date date NOT NULL,
 delivery_date date NOT NULL CHECK(delivery_date>=reference_date), version integer NOT NULL CHECK(version>=1), segment text NOT NULL,
 property_count integer NOT NULL CHECK(property_count>0), area numeric NOT NULL CHECK(area>0), weighted_vacancy_raw numeric NOT NULL CHECK(weighted_vacancy_raw BETWEEN 0 AND 100),
 source_digest text NOT NULL CHECK(source_digest ~ '^[a-f0-9]{64}$'), source_url text NOT NULL,
 vacancy_unit text NOT NULL DEFAULT 'UNVERIFIED' CHECK(vacancy_unit IN ('UNVERIFIED','FRACTION_VERIFIED')),
 publication_allowed boolean NOT NULL DEFAULT false CHECK(NOT publication_allowed), imported_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(cnpj,isin,reference_date,version,source_digest)
);
ALTER TABLE scope3_market_internal.cvm_fii_property_history ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON scope3_market_internal.cvm_fii_property_history FROM PUBLIC,anon,authenticated,service_role;
CREATE INDEX IF NOT EXISTS cvm_fii_property_date_lookup ON scope3_market_internal.cvm_fii_property_history(cnpj,isin,delivery_date,reference_date);