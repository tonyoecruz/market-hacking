-- Apply only after explicit operational approval, never from the workflow.
-- Provision a separate LOGIN member and its verified-TLS URL out of band.
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='scope3_cvm_history_backfill') THEN
    CREATE ROLE scope3_cvm_history_backfill NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
  END IF;
END $$;
GRANT USAGE ON SCHEMA scope3_market_internal TO scope3_cvm_history_backfill;
GRANT SELECT, INSERT ON scope3_market_internal.history_research_batches,
    scope3_market_internal.history_research_rows TO scope3_cvm_history_backfill;

-- No access to previously imported batches or to other private tables.
DROP POLICY IF EXISTS cvm_history_backfill_read ON scope3_market_internal.history_research_batches;
CREATE POLICY cvm_history_backfill_read ON scope3_market_internal.history_research_batches
    FOR SELECT TO scope3_cvm_history_backfill
    USING (kind='stocks' AND batch_id ~ '^cvm_stock_backfill_202[345]-q[1-4]_v1$');
DROP POLICY IF EXISTS cvm_history_backfill_insert ON scope3_market_internal.history_research_batches;
CREATE POLICY cvm_history_backfill_insert ON scope3_market_internal.history_research_batches
    FOR INSERT TO scope3_cvm_history_backfill
    WITH CHECK (kind='stocks' AND NOT publication_allowed
        AND batch_id ~ '^cvm_stock_backfill_202[345]-q[1-4]_v1$');
DROP POLICY IF EXISTS cvm_history_backfill_read ON scope3_market_internal.history_research_rows;
CREATE POLICY cvm_history_backfill_read ON scope3_market_internal.history_research_rows
    FOR SELECT TO scope3_cvm_history_backfill
    USING (batch_id ~ '^cvm_stock_backfill_202[345]-q[1-4]_v1$');
DROP POLICY IF EXISTS cvm_history_backfill_insert ON scope3_market_internal.history_research_rows;
CREATE POLICY cvm_history_backfill_insert ON scope3_market_internal.history_research_rows
    FOR INSERT TO scope3_cvm_history_backfill
    WITH CHECK (batch_id ~ '^cvm_stock_backfill_202[345]-q[1-4]_v1$'
        AND cutoff BETWEEN DATE '2023-04-01' AND DATE '2025-10-31'
        AND batch_id = 'cvm_stock_backfill_' || to_char(cutoff,'YYYY-"q"Q') || '_v1'
        AND payload->>'publication_allowed' = 'false');
