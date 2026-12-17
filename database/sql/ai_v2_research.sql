-- Candidate V2: lagged relative strength, risk filter, and unallocated CDI proxy.
-- Frozen rules; this already-inspected interval is retrospective, not an independent holdout.
-- All decisions use data through the prior month, execution at following month end.
-- Equal 10% slots, maximum ten. Unfilled slots earn gross CDI proxy, not an actual cash product.
-- Conservative research cost: 0.20% of risk allocation each month (round trip).
WITH calendar AS MATERIALIZED (
 SELECT (x->>'date')::date AS d,date_trunc('month',(x->>'date')::date)::date AS m
 FROM scope3_market_internal.bolsai_pro_evidence e CROSS JOIN LATERAL jsonb_array_elements(e.payload->'monthly') x
 WHERE dataset='MONTHLY_BENCHMARK' AND ticker='IBOV'
 AND (x->>'date')::date >= date '2025-01-01' AND (x->>'date')::date <= date '2026-11-30'
), ids AS MATERIALIZED (
 SELECT ticker,'stocks' AS kind FROM scope3_market_internal.asset_identity_links WHERE asset_type='stocks' AND identity_status IN ('CANDIDATE','ISIN_MATCH') GROUP BY ticker HAVING count(DISTINCT cnpj)=1
 UNION ALL SELECT ticker,'fiis' FROM scope3_market_internal.asset_identity_links WHERE asset_type='fiis' AND identity_status='ISIN_MATCH' GROUP BY ticker HAVING count(DISTINCT cnpj)=1
 UNION ALL SELECT ticker,'etfs' FROM (VALUES ('BBSD11'),('BOVA11'),('BRAX11'),('CMDB11'),('DIVO11'),('ECOO11'),('FIND11'),('GOVE11'),('ISUS11'),('MATB11'),('PIBB11'),('SMAL11')) v(ticker)
), series AS MATERIALIZED (
 SELECT i.kind,i.ticker,c.m,c.d,(x->>'adjusted_close')::numeric AS price,(x->>'liquidity_21_sessions')::numeric AS liquidity
 FROM ids i JOIN scope3_market_internal.bolsai_pro_evidence e USING(ticker)
 CROSS JOIN LATERAL jsonb_array_elements(e.payload->'monthly') x JOIN calendar c ON c.d=(x->>'date')::date
 WHERE e.dataset='MONTHLY_PRICE' AND (x->>'adjusted_close')::numeric>0
), returns AS MATERIALIZED (
 SELECT *,lag(price) OVER(PARTITION BY kind,ticker ORDER BY m) AS previous_price,lag(m) OVER(PARTITION BY kind,ticker ORDER BY m) AS previous_month
 FROM series
), intervals AS MATERIALIZED (
 SELECT a.m,a.d,b.d AS end_d,
   exp(sum(ln(1+r.value/100))) AS cash_factor,count(*) AS cash_sessions
 FROM calendar a JOIN calendar b ON b.m=a.m+interval '1 month'
 JOIN scope3_market_internal.financial_reference_rates r ON r.series='SGS12' AND r.unit='percent_daily'
 AND r.observation_date>a.d AND r.observation_date<=b.d
 GROUP BY a.m,a.d,b.d
), decisions AS MATERIALIZED (
 SELECT m,d FROM calendar WHERE m BETWEEN date '2025-11-01' AND date '2026-10-01'
), cash_signal AS (
 SELECT d.m,exp(sum(ln(i.cash_factor)))-1 AS hurdle
 FROM decisions d JOIN intervals i ON i.m>=d.m-interval '7 months' AND i.m<d.m-interval '1 month'
 GROUP BY d.m HAVING count(*)=6
), signals AS MATERIALIZED (
 SELECT i.kind,i.ticker,d.m,
 max(s.price) FILTER(WHERE s.m=d.m-interval '1 month')/nullif(max(s.price) FILTER(WHERE s.m=d.m-interval '7 months'),0)-1 AS trailing6,
 max(s.price) FILTER(WHERE s.m=d.m-interval '1 month')/nullif(max(s.price) FILTER(WHERE s.m=d.m-interval '4 months'),0)-1 AS trailing3,
 stddev_samp(s.price/s.previous_price-1) FILTER(WHERE s.m>=d.m-interval '6 months' AND s.previous_month=s.m-interval '1 month') AS vol,
 count(*) FILTER(WHERE s.m>=d.m-interval '6 months' AND s.previous_month=s.m-interval '1 month') AS valid_returns,
 max(s.liquidity) FILTER(WHERE s.m=d.m-interval '1 month') AS liquidity
 FROM ids i CROSS JOIN decisions d JOIN returns s ON s.kind=i.kind AND s.ticker=i.ticker AND s.m>=d.m-interval '7 months' AND s.m<d.m
 GROUP BY i.kind,i.ticker,d.m HAVING count(*)=7
), breadth AS (
 SELECT s.kind,s.m,count(*) AS covered,count(*) FILTER(WHERE s.trailing6>c.hurdle AND s.trailing3>0) AS passing
 FROM signals s JOIN cash_signal c USING(m)
 WHERE s.valid_returns=6 AND s.vol>0 AND s.liquidity>=500000
 GROUP BY s.kind,s.m
), ranks AS (
 SELECT s.kind,s.ticker,s.m,row_number() OVER(PARTITION BY s.kind,s.m ORDER BY (s.trailing6-c.hurdle)/s.vol DESC,s.ticker) AS pos
 FROM signals s JOIN cash_signal c USING(m)
 WHERE s.valid_returns=6 AND s.vol>0 AND s.trailing3>0 AND s.trailing6>c.hurdle AND s.liquidity>=500000
), picks AS (
 SELECT * FROM ranks WHERE pos<=10
), realised AS (
 SELECT p.kind,p.m,count(*) AS selected,count(b.price) FILTER(WHERE a.price IS NOT NULL) AS priced,
 sum(b.price/a.price) AS risky_sum,array_agg(p.ticker ORDER BY p.pos) AS tickers
 FROM picks p LEFT JOIN series a ON a.kind=p.kind AND a.ticker=p.ticker AND a.m=p.m
 LEFT JOIN series b ON b.kind=p.kind AND b.ticker=p.ticker AND b.m=p.m+interval '1 month'
 GROUP BY p.kind,p.m
)
SELECT k.kind,to_char(d.m,'YYYY-MM') AS signal_month,to_char(d.m+interval '1 month','YYYY-MM') AS return_month,
 coalesce(r.selected,0) AS selected,coalesce(r.priced,0) AS priced,r.tickers,coalesce(b.covered,0) AS covered,coalesce(b.passing,0) AS passing,
 round(i.cash_factor,10) AS cdi_factor,
 CASE WHEN c.hurdle IS NULL OR coalesce(b.covered,0)<10 OR coalesce(r.selected,0)<>coalesce(r.priced,0) THEN NULL
 ELSE round((coalesce(r.risky_sum,0)/10+(10-coalesce(r.selected,0))*i.cash_factor/10)*(1-.002*coalesce(r.selected,0)/10),10) END AS policy_factor,
 CASE WHEN c.hurdle IS NULL OR coalesce(b.covered,0)<10 THEN NULL WHEN 2*b.passing<b.covered THEN round(i.cash_factor,10) WHEN coalesce(r.selected,0)<>coalesce(r.priced,0) THEN NULL ELSE round((coalesce(r.risky_sum,0)/10+(10-coalesce(r.selected,0))*i.cash_factor/10)*(1-.002*coalesce(r.selected,0)/10),10) END AS breadth_factor,
 round(c.hurdle,8) AS trailing_cdi
 FROM (VALUES ('stocks'),('fiis'),('etfs')) k(kind) CROSS JOIN decisions d
 JOIN intervals i ON i.m=d.m LEFT JOIN cash_signal c ON c.m=d.m LEFT JOIN realised r ON r.kind=k.kind AND r.m=d.m LEFT JOIN breadth b ON b.kind=k.kind AND b.m=d.m ORDER BY k.kind,d.m