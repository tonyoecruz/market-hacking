-- Private read-only projection of non-sensitive IBOV monthly dates and provenance.
-- The owner reads the RLS-protected evidence; the dedicated login cannot read
-- the underlying evidence table or write through this non-updatable view.
CREATE VIEW scope3_market_internal.cvm_history_benchmark_calendar
WITH (security_barrier=true) AS
SELECT (x->>'date')::date AS ranking_date,e.source_digest,e.fetched_at
FROM scope3_market_internal.bolsai_pro_evidence e
CROSS JOIN LATERAL jsonb_array_elements(e.payload->'monthly') x
WHERE e.dataset='MONTHLY_BENCHMARK' AND e.ticker='IBOV';
REVOKE ALL ON scope3_market_internal.cvm_history_benchmark_calendar FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT ON scope3_market_internal.cvm_history_benchmark_calendar TO scope3_cvm_history_backfill;

-- Add narrowly scoped v2 policies; leave all existing v1 policies and legacy
-- batch rows untouched. The group retains its existing SELECT/INSERT grants.
CREATE POLICY cvm_history_aligned_read ON scope3_market_internal.history_research_batches
 FOR SELECT TO scope3_cvm_history_backfill
 USING (kind='stocks' AND batch_id ~ '^cvm_stock_backfill_[0-9]{4}-(0[1-9]|1[0-2]|q[1-4])_v2$');
CREATE POLICY cvm_history_aligned_insert ON scope3_market_internal.history_research_batches
 FOR INSERT TO scope3_cvm_history_backfill
 WITH CHECK (kind='stocks' AND NOT publication_allowed
   AND batch_id ~ '^cvm_stock_backfill_[0-9]{4}-(0[1-9]|1[0-2]|q[1-4])_v2$');
CREATE POLICY cvm_history_aligned_read ON scope3_market_internal.history_research_rows
 FOR SELECT TO scope3_cvm_history_backfill
 USING (batch_id ~ '^cvm_stock_backfill_[0-9]{4}-(0[1-9]|1[0-2]|q[1-4])_v2$');
CREATE POLICY cvm_history_aligned_insert ON scope3_market_internal.history_research_rows
 FOR INSERT TO scope3_cvm_history_backfill
 WITH CHECK (
   batch_id IN ('cvm_stock_backfill_' || to_char(cutoff+1,'YYYY-MM') || '_v2',
                'cvm_stock_backfill_' || to_char(cutoff+1,'YYYY-"q"Q') || '_v2')
   AND cutoff+1 < date_trunc('month',now() AT TIME ZONE 'America/Sao_Paulo')::date
   AND payload->>'ranking_date'=(cutoff+1)::text
   AND payload->>'publication_allowed'='false'
   AND payload->>'accounting_status' IN ('VALID','REVIEW')
   AND EXISTS (SELECT 1 FROM scope3_market_internal.cvm_history_benchmark_calendar cal
      WHERE cal.ranking_date=cutoff+1
        AND cal.source_digest=payload->>'benchmark_source_sha256')
 );
