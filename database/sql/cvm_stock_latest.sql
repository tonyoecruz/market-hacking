-- Private staging only; never expose through the public Data API.
CREATE TABLE IF NOT EXISTS scope3_market_internal.cvm_stock_latest (
    cnpj text PRIMARY KEY CHECK (cnpj ~ '^[0-9]{14}$'),
    reference_date date NOT NULL,
    source text NOT NULL CHECK (source IN ('CVM_DFP','CVM_ITR')),
    document_version integer NOT NULL CHECK (document_version > 0),
    annual_base_version integer NOT NULL CHECK (annual_base_version >= 0),
    fetched_at timestamptz NOT NULL DEFAULT now(),
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    publication_allowed boolean NOT NULL DEFAULT false CHECK (NOT publication_allowed)
);
ALTER TABLE scope3_market_internal.cvm_stock_latest ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON scope3_market_internal.cvm_stock_latest FROM PUBLIC, anon, authenticated, service_role;
