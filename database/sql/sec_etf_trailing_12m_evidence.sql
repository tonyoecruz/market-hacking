-- Trailing fund-reported returns. Not exchange-price execution or strategy results.
CREATE OR REPLACE VIEW scope3_market_internal.sec_etf_trailing_12m_evidence
WITH (security_invoker=true) AS
WITH rolling AS (
 SELECT series_id,class_id,ticker,return_month AS end_month,
 min(return_month) OVER w AS start_month,
 count(*) OVER w AS month_count,
 min(ticker) OVER w AS min_ticker,max(ticker) OVER w AS max_ticker,
 max(earliest_evidence_date) OVER w AS available_on,
 exp(sum(ln(return_factor)) OVER w)-1 AS trailing_return,
 array_agg(return_factor) OVER w AS monthly_factors
 FROM scope3_market_internal.sec_etf_monthly_return_evidence
 WHERE return_factor>0
 WINDOW w AS (PARTITION BY series_id,class_id ORDER BY return_month ROWS BETWEEN 11 PRECEDING AND CURRENT ROW)
)
SELECT series_id,class_id,ticker,start_month,end_month,available_on,trailing_return,monthly_factors,
 'USD'::text AS currency,'SEC_NPORT_FUND_REPORTED'::text AS return_basis,
 false AS publication_allowed
FROM rolling
WHERE month_count=12 AND start_month=(end_month-interval '11 months')::date
 AND min_ticker=max_ticker;
REVOKE ALL ON scope3_market_internal.sec_etf_trailing_12m_evidence FROM PUBLIC,anon,authenticated,service_role;
