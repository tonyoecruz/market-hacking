-- Experimental historical Sharpe, only domestic equity ETFs classified by B3.
-- Source: https://borainvestir.b3.com.br/cotacoes/etfs/ and
-- https://borainvestir.b3.com.br/tipos-de-investimentos/renda-variavel/etfs/alem-do-ibovespa-b3-conheca-os-indices-de-acoes-que-mais-renderam/
-- Retrospective classification; fixed 13.75% rate is the legacy model parameter,
-- not a claim about historic rates. CDI benchmark uses actual observations.
WITH prices AS MATERIALIZED (
 SELECT e.ticker,(x->>'date')::date AS d,(x->>'close')::numeric AS close,(x->>'adjusted_close')::numeric AS adj,(x->>'liquidity_21_sessions')::numeric AS liq
 FROM scope3_market_internal.bolsai_pro_evidence e CROSS JOIN LATERAL jsonb_array_elements(e.payload->'monthly') x WHERE dataset='MONTHLY_PRICE'
), months AS (
 SELECT (x->>'date')::date AS d,date_trunc('month',(x->>'date')::date)::date AS m
 FROM scope3_market_internal.bolsai_pro_evidence e CROSS JOIN LATERAL jsonb_array_elements(e.payload->'monthly') x
 WHERE dataset='MONTHLY_BENCHMARK' AND ticker='IBOV' AND (x->>'date')::date>=date_trunc('month',now() AT TIME ZONE 'America/Sao_Paulo')-interval '13 months' AND (x->>'date')::date<date_trunc('month',now() AT TIME ZONE 'America/Sao_Paulo')
), ids(ticker) AS (VALUES ('BBSD11'),('BOVA11'),('BRAX11'),('CMDB11'),('DIVO11'),('ECOO11'),('FIND11'),('GOVE11'),('ISUS11'),('MATB11'),('PIBB11'),('SMAL11')),
history AS MATERIALIZED (
 SELECT p.ticker,p.d,p.adj,p.liq,date_trunc('month',p.d)::date AS m,
 lag(p.adj) OVER(PARTITION BY p.ticker ORDER BY p.d) AS prev_adj,
 lag(date_trunc('month',p.d)::date) OVER(PARTITION BY p.ticker ORDER BY p.d) AS prev_month
 FROM prices p JOIN ids USING(ticker) WHERE p.adj>0
), signals AS (
 SELECT i.ticker,m.m,
 max(h.adj) FILTER(WHERE h.m=m.m-interval '1 month')/nullif(max(h.adj) FILTER(WHERE h.m=m.m-interval '13 months'),0)-1 AS trailing_return,
 stddev_samp(h.adj/h.prev_adj-1) FILTER(WHERE h.m>=m.m-interval '12 months' AND h.prev_month=h.m-interval '1 month')*sqrt(12) AS vol,
 count(DISTINCT h.m) AS observations,
 count(*) FILTER(WHERE h.m>=m.m-interval '12 months' AND h.prev_month=h.m-interval '1 month') AS valid_returns,
 max(h.liq) FILTER(WHERE h.m=m.m-interval '1 month') AS liquidity
 FROM ids i CROSS JOIN months m JOIN history h ON h.ticker=i.ticker AND h.m>=m.m-interval '13 months' AND h.m<m.m
 JOIN prices execution ON execution.ticker=i.ticker AND execution.d=m.d AND execution.adj>0
 GROUP BY i.ticker,m.m
), ranked AS (
 SELECT 'sharpe' AS model,m,ticker,row_number() OVER(PARTITION BY m ORDER BY (trailing_return-.1375)/vol DESC,ticker) AS pos,count(*) OVER(PARTITION BY m) AS universe
 FROM signals WHERE observations=13 AND valid_returns=12 AND liquidity>0 AND vol>0 AND trailing_return IS NOT NULL
), picks AS (
 SELECT model,m,ticker,pos,universe,(11-pos)::numeric/55 AS weight FROM ranked WHERE pos<=10 AND universe>=10
), bm AS (
 SELECT a.m AS start_m,b.m AS end_m,exp(sum(ln(1+r.value/100))) AS factor,count(*) AS sessions
 FROM months a JOIN months b ON b.m=a.m+interval '1 month'
 JOIN scope3_market_internal.financial_reference_rates r ON r.series='SGS12' AND r.unit='percent_daily' AND r.observation_date>a.d AND r.observation_date<=b.d
 GROUP BY 1,2
), dynamic_month AS (
 SELECT s.model,s.m,count(*) AS n,sum(s.weight*p1.adj/p0.adj) AS factor
 FROM picks s JOIN months a ON a.m=s.m JOIN months b ON b.m=a.m+interval '1 month'
 JOIN prices p0 ON p0.ticker=s.ticker AND p0.d=a.d AND p0.adj>0
 JOIN prices p1 ON p1.ticker=s.ticker AND p1.d=b.d AND p1.adj>0
 GROUP BY 1,2
), initial AS (
 SELECT s.* FROM picks s WHERE s.m=(SELECT min(m) FROM months)
), fixed_nav AS (
 SELECT s.model,b.m,count(*) AS n,sum(s.weight*p1.adj/p0.adj) AS nav
 FROM initial s JOIN months a ON a.m=s.m CROSS JOIN months b
 JOIN prices p0 ON p0.ticker=s.ticker AND p0.d=a.d AND p0.adj>0
 JOIN prices p1 ON p1.ticker=s.ticker AND p1.d=b.d AND p1.adj>0
 GROUP BY 1,2
), summary AS (
 SELECT model,count(DISTINCT m) AS ranking_months,min(universe) AS min_eligible FROM picks GROUP BY 1
), perf AS (
 SELECT s.model,s.ranking_months,s.min_eligible, f.m AS month,f.n AS fixed_n,f.nav,
 d.n AS dynamic_n,d.factor AS dynamic_factor,b.factor AS cdi_factor,b.sessions
 FROM summary s JOIN fixed_nav f ON f.model=s.model
 LEFT JOIN dynamic_month d ON d.model=s.model AND d.m=f.m-interval '1 month'
 LEFT JOIN bm b ON b.end_m=f.m
)
SELECT model,to_char(month,'YYYY-MM') AS month,ranking_months,min_eligible,fixed_n,
 CASE WHEN fixed_n=10 THEN round(nav,10) END AS fixed_nav,
 dynamic_n,CASE WHEN dynamic_n=10 THEN round(dynamic_factor,10) END AS dynamic_factor,
 round(cdi_factor,10) AS cdi_factor,sessions
 FROM perf ORDER BY model,month