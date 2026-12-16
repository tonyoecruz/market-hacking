CREATE TABLE IF NOT EXISTS scope3_market_internal.cvm_ipe_event_candidates (
 cnpj text NOT NULL CHECK(cnpj ~ '^[0-9]{14}$'),
 delivery_date date NOT NULL,
 protocol text NOT NULL CHECK(length(protocol) BETWEEN 1 AND 100),
 version text NOT NULL CHECK(length(version) BETWEEN 1 AND 40),
 category text NOT NULL,
 subject text NOT NULL,
 document_url text NOT NULL CHECK(document_url ~ '^https?://'),
 source_digest text NOT NULL CHECK(source_digest ~ '^[0-9a-f]{64}$'),
 event_verified boolean NOT NULL DEFAULT false CHECK(NOT event_verified),
 PRIMARY KEY(protocol,version,source_digest)
);
ALTER TABLE scope3_market_internal.cvm_ipe_event_candidates ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON scope3_market_internal.cvm_ipe_event_candidates FROM PUBLIC,anon,authenticated,service_role;
CREATE TABLE IF NOT EXISTS scope3_market_internal.verified_corporate_actions (
 event_id text PRIMARY KEY,
 isin text NOT NULL CHECK(isin ~ '^[A-Z]{2}[A-Z0-9]{9}[0-9]$'),
 event_type text NOT NULL CHECK(event_type IN ('DIVIDEND','JCP','AMORTIZATION','SPLIT','REVERSE_SPLIT','BONUS')),
 ex_date date NOT NULL,
 announced_on date NOT NULL CHECK(announced_on<=ex_date),
 payment_date date CHECK(payment_date IS NULL OR payment_date>=ex_date),
 currency text NOT NULL CHECK(currency='BRL'),
 cash_per_old_unit numeric,
 new_units_per_old_unit numeric,
 protocol text NOT NULL, version text NOT NULL,
 source_digest text NOT NULL,
 document_digest text NOT NULL CHECK(document_digest ~ '^[0-9a-f]{64}$'),
 reviewed_at timestamptz NOT NULL,
 publication_allowed boolean NOT NULL DEFAULT false CHECK(NOT publication_allowed),
 FOREIGN KEY(protocol,version,source_digest) REFERENCES scope3_market_internal.cvm_ipe_event_candidates(protocol,version,source_digest),
 CHECK((event_type IN ('DIVIDEND','JCP','AMORTIZATION') AND cash_per_old_unit IS NOT NULL AND cash_per_old_unit>=0 AND new_units_per_old_unit IS NULL)
 OR (event_type IN ('SPLIT','REVERSE_SPLIT','BONUS') AND new_units_per_old_unit IS NOT NULL AND new_units_per_old_unit>0 AND cash_per_old_unit IS NULL))
);
ALTER TABLE scope3_market_internal.verified_corporate_actions ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON scope3_market_internal.verified_corporate_actions FROM PUBLIC,anon,authenticated,service_role;
