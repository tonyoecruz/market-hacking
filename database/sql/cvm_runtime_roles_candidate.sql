-- Candidate: apply only after private CVM staging migration, never to production automatically.
-- Group roles only; actual login credentials are provisioned separately.
DO $$
BEGIN
 IF NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='scope3_cvm_writer') THEN CREATE ROLE scope3_cvm_writer NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS; END IF;
 IF NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='scope3_cvm_reader') THEN CREATE ROLE scope3_cvm_reader NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS; END IF;
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname IN ('scope3_cvm_writer','scope3_cvm_reader') AND (rolsuper OR rolbypassrls OR rolcanlogin OR rolcreaterole OR rolcreatedb OR rolreplication)) THEN RAISE EXCEPTION 'Unexpected role attributes'; END IF;
END $$;
GRANT USAGE ON SCHEMA scope3_market_internal TO scope3_cvm_writer,scope3_cvm_reader;
DO $$
DECLARE t text;
BEGIN
 FOREACH t IN ARRAY ARRAY['cvm_fii_latest','cvm_stock_latest','cvm_fii_monthly_yield_history'] LOOP
   EXECUTE format('REVOKE ALL ON scope3_market_internal.%I FROM scope3_cvm_writer,scope3_cvm_reader',t);
   EXECUTE format('GRANT SELECT, INSERT ON scope3_market_internal.%I TO scope3_cvm_writer',t);
   IF t <> 'cvm_fii_monthly_yield_history' THEN
     EXECUTE format('GRANT UPDATE ON scope3_market_internal.%I TO scope3_cvm_writer',t);
   END IF;
   EXECUTE format('GRANT SELECT ON scope3_market_internal.%I TO scope3_cvm_reader',t);
   EXECUTE format('DROP POLICY IF EXISTS scope3_cvm_writer_select ON scope3_market_internal.%I',t);
   EXECUTE format('DROP POLICY IF EXISTS scope3_cvm_writer_insert ON scope3_market_internal.%I',t);
   EXECUTE format('DROP POLICY IF EXISTS scope3_cvm_writer_update ON scope3_market_internal.%I',t);
   EXECUTE format('DROP POLICY IF EXISTS scope3_cvm_reader_select ON scope3_market_internal.%I',t);
   EXECUTE format('CREATE POLICY scope3_cvm_writer_select ON scope3_market_internal.%I FOR SELECT TO scope3_cvm_writer USING (NOT publication_allowed)',t);
   EXECUTE format('CREATE POLICY scope3_cvm_writer_insert ON scope3_market_internal.%I FOR INSERT TO scope3_cvm_writer WITH CHECK (NOT publication_allowed)',t);
   IF t <> 'cvm_fii_monthly_yield_history' THEN
     EXECUTE format('CREATE POLICY scope3_cvm_writer_update ON scope3_market_internal.%I FOR UPDATE TO scope3_cvm_writer USING (NOT publication_allowed) WITH CHECK (NOT publication_allowed)',t);
   END IF;
   EXECUTE format('CREATE POLICY scope3_cvm_reader_select ON scope3_market_internal.%I FOR SELECT TO scope3_cvm_reader USING (NOT publication_allowed)',t);
 END LOOP;
END $$;
