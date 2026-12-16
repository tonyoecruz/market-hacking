-- Research-only fund-reported returns, not exchange-price returns.
-- SEC N-PORT B.5: three months, oldest to newest. Only exact month-end reports.
CREATE OR REPLACE VIEW scope3_market_internal.sec_etf_monthly_return_evidence
WITH (security_invoker=true) AS
WITH expanded AS (
 SELECT e.series_id,e.class_id,e.ticker,e.filing_date,e.identity_available_on,e.classification_available_on,
 (date_trunc('month',e.report_date)::date - make_interval(months => (3-v.ordinality)::int))::date AS return_month,
 CASE WHEN v.val ~ '^-?[0-9]+(\.[0-9]+)?$' THEN v.val::numeric END AS return_pct
 FROM scope3_market_internal.sec_etf_return_evidence e
 CROSS JOIN LATERAL jsonb_array_elements_text(e.returns_percent) WITH ORDINALITY AS v(val,ordinality)
 WHERE e.report_date=(date_trunc('month',e.report_date)+interval '1 month - 1 day')::date
), grouped AS (
 SELECT series_id,class_id,return_month,min(ticker) AS ticker,min(return_pct) AS return_pct,
 min(greatest(filing_date,identity_available_on,classification_available_on)) AS earliest_evidence_date,
 count(*) AS supporting_rows
 FROM expanded
 GROUP BY series_id,class_id,return_month
 HAVING count(DISTINCT ticker)=1 AND count(DISTINCT return_pct)=1
 AND count(return_pct)=count(*) AND min(return_pct)>-100
)
SELECT *,1+return_pct/100 AS return_factor,false AS publication_allowed FROM grouped;
REVOKE ALL ON scope3_market_internal.sec_etf_monthly_return_evidence FROM PUBLIC,anon,authenticated,service_role;
