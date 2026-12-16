CREATE OR REPLACE VIEW scope3_market_internal.sec_etf_return_evidence
WITH (security_invoker=true) AS
SELECT n.accession,n.return_id,n.series_id,n.class_id,s.ticker,n.report_date,n.filing_date,
 n.returns_percent,n.source_digest AS return_digest,
 c.filing_date AS classification_available_on,c.source_digest AS classification_digest,
 s.observed_on AS identity_available_on,s.source_digest AS identity_digest,
 false AS publication_allowed
FROM scope3_market_internal.sec_nport_history n
JOIN LATERAL (
 SELECT c.is_etf,c.filing_date,c.source_digest FROM scope3_market_internal.sec_ncen_history c
 WHERE c.series_id=n.series_id AND c.filing_date<=n.report_date
 ORDER BY c.filing_date DESC,c.report_date DESC,c.accession DESC LIMIT 1
) c ON c.is_etf IS TRUE
JOIN LATERAL (
 SELECT s.ticker,s.observed_on,s.source_digest FROM scope3_market_internal.sec_class_snapshot s
 WHERE s.series_id=n.series_id AND s.class_id=n.class_id AND s.observed_on<=n.report_date
 ORDER BY s.observed_on DESC LIMIT 1
) s ON true
WHERE NOT EXISTS (SELECT 1 FROM scope3_market_internal.sec_ncen_history x
 WHERE x.series_id=n.series_id AND x.filing_date=c.filing_date AND x.is_etf IS DISTINCT FROM c.is_etf);
REVOKE ALL ON scope3_market_internal.sec_etf_return_evidence FROM PUBLIC,anon,authenticated,service_role;
