-- Private exploratory comparison. Vendor-adjusted series, not verified total return.
-- Retrospective surviving universe; previous-month close/liquidity signals;
-- CVM delivery strictly before entry; payments received before entry.
WITH prices AS (
 SELECT e.ticker,(x->>'date')::date AS d,(x->>'close')::numeric AS close,(x->>'adjusted_close')::numeric AS adj,(x->>'liquidity_21_sessions')::numeric AS liq
 FROM scope3_market_internal.bolsai_pro_evidence e CROSS JOIN LATERAL jsonb_array_elements(e.payload->'monthly') x WHERE dataset='MONTHLY_PRICE'
), months AS (
 SELECT (x->>'date')::date AS d,date_trunc('month',(x->>'date')::date)::date AS m
 FROM scope3_market_internal.bolsai_pro_evidence e CROSS JOIN LATERAL jsonb_array_elements(e.payload->'monthly') x
 WHERE dataset='MONTHLY_BENCHMARK' AND ticker='IBOV' AND (x->>'date')::date>=date_trunc('month',now() AT TIME ZONE 'America/Sao_Paulo')-interval '13 months' AND (x->>'date')::date<date_trunc('month',now() AT TIME ZONE 'America/Sao_Paulo')
), ids AS (
 SELECT DISTINCT ticker,cnpj,isin FROM scope3_market_internal.asset_identity_links WHERE asset_type='fiis' AND identity_status='ISIN_MATCH'
), closes AS (
 SELECT i.ticker,m.m,p.d,p.adj,prior.close,prior.liq,i.cnpj,i.isin FROM ids i CROSS JOIN months m
 JOIN prices p ON p.ticker=i.ticker AND p.d=m.d
 JOIN prices prior ON prior.ticker=i.ticker AND prior.d>=m.m-interval '1 month' AND prior.d<m.m
 WHERE p.adj>0 AND prior.close>0 AND prior.liq>0
), obs AS (
 SELECT c.*,r.vp FROM closes c JOIN LATERAL (
 SELECT (r.payload->>'Valor_Patrimonial_Cotas')::numeric vp
 FROM scope3_market_internal.history_research_rows r JOIN scope3_market_internal.history_research_batches b USING(batch_id)
 WHERE b.kind='fiis' AND r.entity=c.cnpj AND r.payload->>'ISIN'=c.isin AND r.payload->>'book_value_status'='VALID'
 AND r.delivery_date<c.d AND r.cutoff<c.m+interval '2 months'
 ORDER BY r.reference_date DESC,r.delivery_date DESC,r.version DESC,r.cutoff DESC LIMIT 1
 ) r ON r.vp>0
), divs AS (
 SELECT e.ticker,(x->>'payment_date')::date AS paid,(x->>'value_per_share')::numeric AS amount,x->>'adjusted' AS adjusted
 FROM scope3_market_internal.bolsai_pro_evidence e CROSS JOIN LATERAL jsonb_array_elements(e.payload->'payments') x
 WHERE dataset='DIVIDENDS' AND x->>'type'='Rendimento' AND x->>'payment_date' IS NOT NULL
), signals AS (
 SELECT o.m,o.ticker,o.close/o.vp AS pvp,o.liq,sum(v.amount)/o.close AS dy
 FROM obs o JOIN divs v ON v.ticker=o.ticker AND v.paid<o.d AND v.paid>=o.d-interval '12 months'
 GROUP BY 1,2,3,4,o.close HAVING count(*)>=10 AND bool_and(v.adjusted='false' AND v.amount>0)
), eligible AS (
 SELECT *,least(1,greatest(0,(log(10,liq)-4.7)/2.8)) AS quality,CASE WHEN dy<=.12 THEN 1 ELSE greatest(.1,1-(dy*100-12)/10) END AS sustain
 FROM signals WHERE dy>0 AND dy<=.30 AND pvp>0
), magic AS (
 SELECT m,ticker,'magic_fii' AS model,-(rank() OVER(PARTITION BY m ORDER BY dy DESC)+rank() OVER(PARTITION BY m ORDER BY pvp)+.5*rank() OVER(PARTITION BY m ORDER BY liq DESC)) AS score FROM eligible WHERE liq>100000
), discount AS (
 SELECT m,ticker,'desconto_patrimonial' AS model,.35*coalesce((max(pvp) OVER(PARTITION BY m)-pvp)/nullif(max(pvp) OVER(PARTITION BY m)-min(pvp) OVER(PARTITION BY m),0),.5)+.30*least(1,dy/.12)+.25*quality+.10*sustain AS score
 FROM eligible WHERE dy>.06 AND pvp>.4 AND pvp<.95
), bazin AS (
 SELECT m,ticker,'bazin_fii' AS model,.35*coalesce((dy-min(dy) OVER(PARTITION BY m))/nullif(max(dy) OVER(PARTITION BY m)-min(dy) OVER(PARTITION BY m),0),.5)+.30*quality+.20*sustain+.15*greatest(0,1-greatest(.75-pvp,pvp-1.15,0)/.30) AS score
 FROM eligible WHERE liq>500000 AND dy>.06
), ai_inputs AS (
 SELECT m,ticker,
   greatest(0,least(100,100*(1-abs(pvp-.85)/.65))) AS value,
   least(1,dy/.10)*100*(1-least(.10,greatest(0,dy-.10))/.10*.75) AS income,
   (rank() OVER(PARTITION BY m ORDER BY liq)+(count(*) OVER(PARTITION BY m,liq)-1)/2.0-.5)/count(*) OVER(PARTITION BY m)*100 AS liquidity
 FROM eligible WHERE liq>=500000 AND pvp BETWEEN .4 AND 1.5 AND dy BETWEEN .01 AND .20
), ai AS (
 SELECT m,ticker,'estrategia_ia' AS model,round(.90*(.30*value+.30*income+.20*liquidity),2) AS score FROM ai_inputs
), property_signals AS (
 SELECT e.*,q.weighted_vacancy_raw AS vacancy,q.property_count,q.segment
 FROM eligible e JOIN months m ON m.m=e.m JOIN ids i ON i.ticker=e.ticker
 JOIN LATERAL (
 SELECT weighted_vacancy_raw,property_count,segment
 FROM scope3_market_internal.cvm_fii_property_history h
 WHERE h.cnpj=i.cnpj AND h.isin=i.isin AND h.delivery_date<m.d
 AND h.reference_date>=m.d-interval '180 days'
 AND h.weighted_vacancy_raw BETWEEN 0 AND 1
 ORDER BY h.reference_date DESC,h.delivery_date DESC,h.version DESC,h.source_digest LIMIT 1
 ) q ON true
), constant_income AS (
 SELECT m,ticker,'renda_constante' AS model,
 .35*least(1,dy/.12)+.30*quality+.20*greatest(0,1-greatest(.85-pvp,pvp-1.10,0)/.30)+.15*sustain AS score
 FROM property_signals WHERE liq>500000 AND pvp BETWEEN .70 AND 1.20 AND vacancy<.15
), premium AS (
 SELECT m,ticker,'qualidade_premium' AS model,
 .30*quality+.30*least(1,dy/.10)+.20*greatest(0,1-greatest(.85-pvp,pvp-1.10,0)/.30)+.20*sustain AS score
 FROM property_signals WHERE liq>1000000 AND vacancy<.10 AND pvp<1.20 AND property_count>3
 AND lower(segment) ~ 'lajes|galpões|galpoes|shopping|logística|logistica|renda urbana|híbrido|hibrido|corporativ|comerci|varejo|educacional|hotel|hospital|agro|industrial|tijolo'
), ranked AS (
 SELECT *,row_number() OVER(PARTITION BY model,m ORDER BY score DESC,ticker) AS pos,count(*) OVER(PARTITION BY model,m) AS universe
 FROM (SELECT * FROM magic UNION ALL SELECT * FROM discount UNION ALL SELECT * FROM bazin UNION ALL SELECT * FROM ai UNION ALL SELECT * FROM constant_income UNION ALL SELECT * FROM premium) s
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