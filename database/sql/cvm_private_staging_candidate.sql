-- Release candidate only: private CVM staging. No public table or dividend-event migration.
-- Derived from reconciled financial commit e511511e9c717b3128e32a337b1b47bf97c47389.
-- Use with a verified backup, backend role and reviewed production change record.
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '30s';
DO $$
BEGIN
 IF to_regnamespace('scope3_market_internal') IS NULL THEN
   RAISE EXCEPTION 'Required private schema missing';
 END IF;
 IF has_schema_privilege('public','scope3_market_internal','USAGE')
 OR has_schema_privilege('public','scope3_market_internal','CREATE') THEN
   RAISE EXCEPTION 'Private schema is not private';
 END IF;
END $$;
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

ALTER TABLE scope3_market_internal.cvm_fii_monthly_yield_history ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON scope3_market_internal.cvm_fii_monthly_yield_history FROM PUBLIC, anon, authenticated, service_role;
DO $$
DECLARE t text; r text; p text; rel regclass;
BEGIN
 FOREACH t IN ARRAY ARRAY['cvm_fii_latest','cvm_stock_latest','cvm_fii_monthly_yield_history'] LOOP
   rel := to_regclass('scope3_market_internal.' || t);
   IF rel IS NULL OR NOT EXISTS (SELECT 1 FROM pg_class WHERE oid=rel AND relkind='r' AND relrowsecurity) THEN
     RAISE EXCEPTION 'Private table or RLS missing: %',t;
   END IF;
   FOREACH r IN ARRAY ARRAY['anon','authenticated','service_role','public'] LOOP
     FOREACH p IN ARRAY ARRAY['SELECT','INSERT','UPDATE','DELETE','TRUNCATE','REFERENCES','TRIGGER'] LOOP
       IF has_table_privilege(r,rel,p) THEN RAISE EXCEPTION 'Unexpected privilege: % % %',r,t,p; END IF;
     END LOOP;
   END LOOP;
   IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid=rel AND contype='c' AND pg_get_constraintdef(oid) LIKE '%NOT publication_allowed%') THEN
     RAISE EXCEPTION 'Publication guard missing: %',t;
   END IF;
 END LOOP;
END $$;
