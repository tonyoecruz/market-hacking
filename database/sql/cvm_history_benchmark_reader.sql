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
