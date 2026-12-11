-- Internal staging only. Apply through a reviewed migration before enabling the job.
CREATE TABLE IF NOT EXISTS scope3_market_internal.cvm_fii_latest (
    cnpj text PRIMARY KEY CHECK (cnpj ~ '^[0-9]{14}$'),
    reference_date date NOT NULL,
    document_version integer NOT NULL CHECK (document_version > 0),
    delivery_date date NOT NULL CHECK (delivery_date >= reference_date),
    fetched_at timestamptz NOT NULL DEFAULT now(),
    source_url text NOT NULL,
    payload jsonb NOT NULL,
    book_value_status text NOT NULL CHECK (book_value_status IN ('VALID','REVIEW')),
    publication_allowed boolean NOT NULL DEFAULT false CHECK (NOT publication_allowed)
);
ALTER TABLE scope3_market_internal.cvm_fii_latest ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON scope3_market_internal.cvm_fii_latest FROM PUBLIC, anon, authenticated, service_role;
