-- New hypothesis: recurring income above annualized trailing CDI, positive six-month income-aware trend; rank yield penalized by dispersion of monthly paid cash. No tuning or promotion.
-- FII income sensitivity: contiguous raw-close + ex-date income segments; no inferred zero payments.
-- Requires unadjusted positive income only and raw=adjusted at both ends.
-- Accrued income reinvested at monthly close; quarterly decisions frozen V3. Corporate actions not reconciled.
-- Incomplete paths blocked, not certified total return. Research only.
WITH calendar AS MATERIALIZED (
 SELECT (x->>'date')::date AS d,date_trunc('month',(x->>'date')::date)::date AS m
 FROM scope3_market_internal.bolsai_pro_evidence e CROSS JOIN LATERAL jsonb_array_elements(e.payload->'monthly') x
 WHERE dataset='MONTHLY_BENCHMARK' AND ticker='IBOV'
 AND (x->>'date')::date >= date '2023-01-01' AND (x->>'date')::date <= date '2026-11-30'
), ids AS MATERIALIZED (
 SELECT ticker,'fiis' AS kind FROM scope3_market_internal.asset_identity_links WHERE asset_type='fiis' AND identity_status='ISIN_MATCH' GROUP BY ticker HAVING count(DISTINCT cnpj)=1
), raw AS MATERIALIZED (
 SELECT i.kind,i.ticker,c.m,c.d,(x->>'close')::numeric AS close,(x->>'adjusted_close')::numeric AS adj,(x->>'liquidity_21_sessions')::numeric AS liquidity
 FROM ids i JOIN scope3_market_internal.bolsai_pro_evidence e USING(ticker)
 CROSS JOIN LATERAL jsonb_array_elements(e.payload->'monthly') x JOIN calendar c ON c.d=(x->>'date')::date
 WHERE e.dataset='MONTHLY_PRICE' AND (x->>'close')::numeric>0 AND (x->>'adjusted_close')::numeric>0
), prev AS MATERIALIZED (
 SELECT *,lag(close) OVER w AS previous_close,lag(adj) OVER w AS previous_adj,lag(d) OVER w AS previous_d,lag(m) OVER w AS previous_m FROM raw
 WINDOW w AS (PARTITION BY ticker ORDER BY m)
), events AS MATERIALIZED (
 SELECT e.ticker,(x->>'ex_date')::date AS ex_date,(x->>'value_per_share')::numeric AS amount,x->>'type' AS type,x->>'adjusted' AS adjusted
 FROM scope3_market_internal.bolsai_pro_evidence e CROSS JOIN LATERAL jsonb_array_elements(e.payload->'payments') x
 WHERE dataset='DIVIDENDS' AND x->>'ex_date' IS NOT NULL
), factors AS MATERIALIZED (
 SELECT p.*,CASE WHEN p.previous_m=p.m-interval '1 month' AND p.close=p.adj AND p.previous_close=p.previous_adj
 AND e.n>0 AND e.valid THEN (p.close+e.cash)/p.previous_close END AS factor
 FROM prev p LEFT JOIN LATERAL (
 SELECT count(*) n,sum(amount) cash,bool_and(type='Rendimento' AND adjusted='false' AND amount>0) valid
 FROM events e WHERE e.ticker=p.ticker AND e.ex_date>p.previous_d AND e.ex_date<=p.d
 ) e ON true
), segmented AS (
 SELECT *,sum(CASE WHEN factor IS NULL THEN 1 ELSE 0 END) OVER(PARTITION BY ticker ORDER BY m) AS segment FROM factors
), series AS MATERIALIZED (
 SELECT kind,ticker,m,d,liquidity,segment,exp(sum(ln(coalesce(factor,1))) OVER(PARTITION BY ticker,segment ORDER BY m)) AS price
 FROM segmented
), returns AS MATERIALIZED (
 SELECT *,lag(price) OVER(PARTITION BY kind,ticker,segment ORDER BY m) AS previous_price,lag(m) OVER(PARTITION BY kind,ticker ORDER BY m) AS previous_month
 FROM series
), intervals AS MATERIALIZED (
 SELECT a.m,a.d,b.d AS end_d,
   exp(sum(ln(1+r.value/100))) AS cash_factor,count(*) AS cash_sessions
 FROM calendar a JOIN calendar b ON b.m=a.m+interval '1 month'
 JOIN scope3_market_internal.financial_reference_rates r ON r.series='SGS12' AND r.unit='percent_daily'
 AND r.observation_date>a.d AND r.observation_date<=b.d
 GROUP BY a.m,a.d,b.d
), decisions AS MATERIALIZED (
 SELECT m,d FROM calendar WHERE m BETWEEN date '2023-11-01' AND date '2026-10-01'
), cash_signal AS (
 SELECT d.m,exp(sum(ln(i.cash_factor)))-1 AS hurdle
 FROM decisions d JOIN intervals i ON i.m>=d.m-interval '7 months' AND i.m<d.m-interval '1 month'
 GROUP BY d.m HAVING count(*)=6
), signals AS MATERIALIZED (
 SELECT i.kind,i.ticker,d.m,s.segment,
 max(s.price) FILTER(WHERE s.m=d.m-interval '1 month')/nullif(max(s.price) FILTER(WHERE s.m=d.m-interval '7 months'),0)-1 AS trailing6,
 max(s.price) FILTER(WHERE s.m=d.m-interval '1 month')/nullif(max(s.price) FILTER(WHERE s.m=d.m-interval '4 months'),0)-1 AS trailing3,
 stddev_samp(s.price/s.previous_price-1) FILTER(WHERE s.m>=d.m-interval '6 months' AND s.previous_month=s.m-interval '1 month') AS vol,
 count(*) FILTER(WHERE s.m>=d.m-interval '6 months' AND s.previous_month=s.m-interval '1 month') AS valid_returns,
 max(s.liquidity) FILTER(WHERE s.m=d.m-interval '1 month') AS liquidity
 FROM ids i CROSS JOIN decisions d JOIN returns s ON s.kind=i.kind AND s.ticker=i.ticker AND s.m>=d.m-interval '7 months' AND s.m<d.m
 GROUP BY i.kind,i.ticker,d.m,s.segment HAVING count(*)=7
), income_signal AS MATERIALIZED (
 SELECT s.*,v.yield_12m,v.payment_months,v.stability
 FROM signals s JOIN calendar prior ON prior.m=s.m-interval '1 month'
 JOIN raw p ON p.ticker=s.ticker AND p.m=prior.m
 JOIN LATERAL (
   SELECT sum(z.cash)/p.close AS yield_12m,count(*) AS payment_months,
   stddev_pop(z.cash)/nullif(avg(z.cash),0) AS stability
   FROM (
     SELECT date_trunc('month',(x->>'payment_date')::date) AS paid_m,sum((x->>'value_per_share')::numeric) AS cash
     FROM scope3_market_internal.bolsai_pro_evidence e CROSS JOIN LATERAL jsonb_array_elements(e.payload->'payments') x
     WHERE e.dataset='DIVIDENDS' AND e.ticker=s.ticker AND x->>'type'='Rendimento' AND x->>'adjusted'='false'
     AND (x->>'payment_date')::date<=prior.d AND (x->>'payment_date')::date>prior.d-interval '12 months'
     AND (x->>'value_per_share')::numeric>0 GROUP BY 1
   ) z
 ) v ON v.payment_months>=10 AND v.yield_12m BETWEEN .04 AND .20
), breadth AS (
 SELECT s.kind,s.m,count(*) AS covered,count(*) FILTER(WHERE s.trailing6>0 AND s.yield_12m>power(1+c.hurdle,2)-1) AS passing
 FROM income_signal s JOIN cash_signal c USING(m)
 WHERE s.valid_returns=6 AND s.vol>0 AND s.liquidity>=500000
 GROUP BY s.kind,s.m
), ranks AS (
 SELECT s.kind,s.ticker,s.m,s.segment,row_number() OVER(PARTITION BY s.kind,s.m ORDER BY s.yield_12m/(1+s.stability) DESC,s.ticker) AS pos
 FROM income_signal s JOIN cash_signal c USING(m)
 WHERE s.valid_returns=6 AND s.vol>0 AND s.trailing3>0 AND s.trailing6>c.hurdle AND s.liquidity>=500000
), picks AS (
 SELECT * FROM ranks WHERE pos<=10
), quarters AS (
 SELECT d.m,d.d FROM decisions d WHERE extract(month from d.m) IN (2,5,8,11)
), q_picks AS (
 SELECT p.* FROM picks p JOIN quarters q USING(m)
), q_ends AS (
 SELECT q.m,q.d,c.m AS end_m,c.d AS end_d FROM quarters q JOIN calendar c ON c.m>q.m AND c.m<=q.m+interval '3 months'
), q_cash AS (
 SELECT e.m,e.end_m,exp(sum(ln(i.cash_factor))) AS factor,count(*) AS n
 FROM q_ends e JOIN intervals i ON i.m>=e.m AND i.m<e.end_m GROUP BY 1,2
), q_returns AS (
 SELECT k.kind,e.m,e.end_m,count(p.ticker) AS selected,count(b.price) FILTER(WHERE a.price IS NOT NULL) AS priced,
 sum(b.price/a.price) AS risky_sum
 FROM (VALUES ('fiis')) k(kind) CROSS JOIN q_ends e
 LEFT JOIN q_picks p ON p.kind=k.kind AND p.m=e.m
 LEFT JOIN series a ON a.kind=p.kind AND a.ticker=p.ticker AND a.m=e.m AND a.segment=p.segment
 LEFT JOIN series b ON b.kind=p.kind AND b.ticker=p.ticker AND b.m=e.end_m AND b.segment=p.segment
 GROUP BY 1,2,3
), nav AS (
 SELECT r.kind,r.m,r.end_m,r.selected,r.priced,b.covered,b.passing,c.factor AS cdi_nav,
 CASE WHEN b.covered>=10 AND r.selected=r.priced AND c.n=extract(year from age(r.end_m,r.m))*12+extract(month from age(r.end_m,r.m))
 THEN ((coalesce(r.risky_sum,0)/10+(10-r.selected)*c.factor/10)*(1-.002*r.selected/10)) END AS relative_nav,
 CASE WHEN b.covered>=10 AND c.n=extract(year from age(r.end_m,r.m))*12+extract(month from age(r.end_m,r.m))
 THEN CASE WHEN 2*b.passing<b.covered THEN c.factor WHEN r.selected=r.priced THEN ((coalesce(r.risky_sum,0)/10+(10-r.selected)*c.factor/10)*(1-.002*r.selected/10)) END END AS defensive_nav
 FROM q_returns r JOIN q_cash c ON c.m=r.m AND c.end_m=r.end_m
 LEFT JOIN breadth b ON b.kind=r.kind AND b.m=r.m
)
SELECT kind,to_char(m,'YYYY-MM') AS quarter_start,to_char(end_m,'YYYY-MM') AS return_month,selected,priced,covered,passing,
 round(cdi_nav/nullif(lag(cdi_nav,1,1::numeric) OVER(PARTITION BY kind,m ORDER BY end_m),0),10) AS cdi_factor,
 round(relative_nav/nullif(lag(relative_nav,1,1::numeric) OVER(PARTITION BY kind,m ORDER BY end_m),0),10) AS relative_factor,
 round(defensive_nav/nullif(lag(defensive_nav,1,1::numeric) OVER(PARTITION BY kind,m ORDER BY end_m),0),10) AS defensive_factor
 FROM nav ORDER BY kind,end_m