-- Research only. Apply through reviewed migration after CI.
CREATE TABLE IF NOT EXISTS scope3_market_internal.sec_nport_history (
 accession text NOT NULL,
 series_id text NOT NULL CHECK (series_id ~ '^S[0-9]+$'),
 return_id text NOT NULL CHECK (return_id ~ '^[0-9]+ (class_id ~ '^C[0-9]+$'),
 filing_date date NOT NULL,
 report_date date NOT NULL,
 returns_percent jsonb NOT NULL CHECK (jsonb_typeof(returns_percent) = 'array' AND jsonb_array_length(returns_percent)=3),
 source_digest text NOT NULL CHECK (source_digest ~ '^[0-9a-f]{64}$'),
 publication_allowed boolean NOT NULL DEFAULT false CHECK (NOT publication_allowed),
 imported_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY (accession,return_id),
 CHECK (filing_date >= report_date)
);
ALTER TABLE scope3_market_internal.sec_nport_history ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON scope3_market_internal.sec_nport_history FROM PUBLIC, anon, authenticated, service_role;
),
 class_id text CHECK (class_id ~ '^C[0-9]+$'),
 filing_date date NOT NULL,
 report_date date NOT NULL,
 returns_percent jsonb NOT NULL CHECK (jsonb_typeof(returns_percent) = 'array' AND jsonb_array_length(returns_percent)=3),
 source_digest text NOT NULL CHECK (source_digest ~ '^[0-9a-f]{64}$'),
 publication_allowed boolean NOT NULL DEFAULT false CHECK (NOT publication_allowed),
 imported_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY (accession,class_id),
 CHECK (filing_date >= report_date)
);
ALTER TABLE scope3_market_internal.sec_nport_history ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON scope3_market_internal.sec_nport_history FROM PUBLIC, anon, authenticated, service_role;
