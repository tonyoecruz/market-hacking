WITH calendar AS (
 SELECT (x->>'date')::date d,to_char((x->>'date')::date,'YYYY-MM') AS month,(x->>'close')::numeric AS ibov
 FROM scope3_market_internal.bolsai_pro_evidence e CROSS JOIN LATERAL jsonb_array_elements(e.payload->'monthly') x WHERE dataset='MONTHLY_BENCHMARK' AND ticker='IBOV'
 AND (x->>'date')::date>=date_trunc('month',now() AT TIME ZONE 'America/Sao_Paulo')-interval '13 months' AND (x->>'date')::date<date_trunc('month',now() AT TIME ZONE 'America/Sao_Paulo')
), cal AS (
 SELECT *,lag(d) OVER(ORDER BY d) prev FROM calendar
), prices AS (
 SELECT c.month,e.ticker,(x->>'adjusted_close')::numeric AS price
 FROM scope3_market_internal.bolsai_pro_evidence e CROSS JOIN LATERAL jsonb_array_elements(e.payload->'monthly') x JOIN cal c ON c.d=(x->>'date')::date
 WHERE dataset='MONTHLY_PRICE' AND e.ticker=ANY(:tickers)
), cash AS (
 SELECT c.month,exp(sum(ln(1+r.value/100))) AS factor,count(*) AS sessions FROM cal c JOIN scope3_market_internal.financial_reference_rates r ON r.series='SGS12' AND r.unit='percent_daily' AND r.observation_date>c.prev AND r.observation_date<=c.d GROUP BY c.month
)
SELECT c.month,c.ibov,b.factor AS cdi_factor,b.sessions,
 coalesce((SELECT jsonb_object_agg(ticker,price) FROM prices p WHERE p.month=c.month AND p.price>0),'{}'::jsonb) AS prices
 FROM cal c LEFT JOIN cash b USING(month) ORDER BY c.month