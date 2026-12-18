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
) SELECT model,to_char(m,'YYYY-MM') AS month,array_agg(ticker ORDER BY pos) FILTER(WHERE pos<=10) AS picks,count(*) AS eligible FROM ranked GROUP BY model,m ORDER BY model,m