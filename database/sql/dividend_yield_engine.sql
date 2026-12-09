-- Private proventos and calculations; payload retains every event in each immutable delivery.
CREATE TABLE IF NOT EXISTS scope3_market_internal.dividend_history_snapshots (
 provider text NOT NULL, isin text NOT NULL, as_of date NOT NULL, delivery_id text NOT NULL,
 delivery_sha256 text NOT NULL CHECK(delivery_sha256 ~ '^[0-9a-f]{64}$'),
 ticker text NOT NULL, asset_type text NOT NULL CHECK(asset_type IN ('stocks','fiis')),
 payload jsonb NOT NULL CHECK(jsonb_typeof(payload)='object'),
 result jsonb NOT NULL CHECK(jsonb_typeof(result)='object'),
 dy_ttm numeric CHECK(dy_ttm>=0),
 status text NOT NULL CHECK(status IN ('COMPLETE','REVIEW')),
 imported_at timestamptz NOT NULL DEFAULT now(),
 publication_allowed boolean NOT NULL DEFAULT false CHECK(NOT publication_allowed),
 PRIMARY KEY(provider,isin,as_of,delivery_id),
 CHECK((status='COMPLETE')=(dy_ttm IS NOT NULL))
);
CREATE OR REPLACE VIEW scope3_market_internal.dividend_event_history
WITH(security_invoker=true) AS
SELECT s.provider,s.isin,s.ticker,s.asset_type,s.as_of,s.delivery_id,
 e.value->>'event_id' AS event_id,e.value AS event,false AS publication_allowed
FROM scope3_market_internal.dividend_history_snapshots s
CROSS JOIN LATERAL jsonb_array_elements(s.payload->'events') e(value);
CREATE TABLE IF NOT EXISTS scope3_market_internal.cvm_fii_monthly_yield_history (
 cnpj text NOT NULL CHECK(cnpj ~ '^[0-9]{14}$'),
 reference_date date NOT NULL, document_version integer NOT NULL CHECK(document_version>0),
 delivery_date date NOT NULL CHECK(delivery_date>=reference_date),
 source_url text NOT NULL, payload jsonb NOT NULL,
 reported_monthly_yield_raw numeric,
 imported_at timestamptz NOT NULL DEFAULT now(),
 publication_allowed boolean NOT NULL DEFAULT false CHECK(NOT publication_allowed),
 PRIMARY KEY(cnpj,reference_date,document_version)
);
ALTER TABLE scope3_market_internal.dividend_history_snapshots ENABLE ROW LEVEL SECURITY;
ALTER TABLE scope3_market_internal.cvm_fii_monthly_yield_history ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON scope3_market_internal.dividend_history_snapshots,
 scope3_market_internal.dividend_event_history,scope3_market_internal.cvm_fii_monthly_yield_history
 FROM PUBLIC,anon,authenticated,service_role;
