-- Financial evidence audit, not an independent certification.
WITH price_rows AS MATERIALIZED (
 SELECT q.asset_type,e.ticker,(x->>'date')::date AS d,(x->>'close')::numeric AS raw,(x->>'adjusted_close')::numeric AS adj
 FROM scope3_market_internal.bolsai_pro_evidence e JOIN scope3_market_internal.bolsai_quote_cache q USING(ticker)
 CROSS JOIN LATERAL jsonb_array_elements(e.payload->'monthly') x WHERE e.dataset='MONTHLY_PRICE'
 AND (x->>'date')::date BETWEEN '2025-11-01' AND '2026-11-30'
), series AS (
 SELECT asset_type,ticker,count(DISTINCT date_trunc('month',d)) AS months,count(*) AS rows,bool_and(raw=adj) AS unchanged
 FROM price_rows GROUP BY 1,2
), distributions AS (
 SELECT e.ticker,count(*) AS payments
 FROM scope3_market_internal.bolsai_pro_evidence e CROSS JOIN LATERAL jsonb_array_elements(e.payload->'payments') x
 WHERE e.dataset='DIVIDENDS' AND (x->>'ex_date')::date>'2025-11-28' AND (x->>'ex_date')::date<='2026-11-30' AND (x->>'value_per_share')::numeric>0
 GROUP BY 1
), raw_checks AS (
 SELECT q.asset_type,q.ticker,b.close_per_unit AS official,q.close AS provider
 FROM scope3_market_internal.bolsai_quote_cache q JOIN scope3_market_internal.b3_daily_quotes b ON b.ticker=q.ticker AND b.trading_date=q.trade_date
 WHERE b.market_type='010' AND b.currency='BRL' AND b.close_per_unit>0
), audit AS (
 SELECT s.asset_type,count(*) AS series_count,count(*) FILTER(WHERE months=13 AND rows=13) AS complete_year,
 count(*) FILTER(WHERE unchanged AND coalesce(d.payments,0)>0) AS identical_with_cash
 FROM series s LEFT JOIN distributions d USING(ticker) GROUP BY 1
), matched AS (
 SELECT asset_type,count(*) AS quotes_compared,count(*) FILTER(WHERE abs(official-provider)<=.01) AS quotes_matching FROM raw_checks GROUP BY 1
)
SELECT a.*,coalesce(m.quotes_compared,0) AS quotes_compared,coalesce(m.quotes_matching,0) AS quotes_matching,
 (SELECT count(*) FROM scope3_market_internal.verified_corporate_actions) AS verified_events,
 (SELECT count(*) FROM scope3_market_internal.financial_reference_rates WHERE series='SGS12' AND observation_date>'2025-11-28' AND observation_date<='2026-11-30') AS cdi_observations,
 (SELECT round((exp(sum(ln(1+value/100)))-1)*100,8) FROM scope3_market_internal.financial_reference_rates WHERE series='SGS12' AND unit='percent_daily' AND observation_date>'2025-11-28' AND observation_date<='2026-11-30') AS cdi_pct
 FROM audit a LEFT JOIN matched m USING(asset_type) ORDER BY asset_type