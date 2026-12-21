-- V3 hybrid research, fixed equal factor weights, no optimization or approval.
-- Financial inputs lagged one further month; same retrospective 12-month sample.
-- Stock/FII selection adds fundamentals; ETF remains price-based pending historical fund metrics.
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
), st_prices AS MATERIALIZED (
 SELECT e.ticker,(x->>'date')::date AS d,(x->>'close')::numeric AS close,(x->>'adjusted_close')::numeric AS adj,(x->>'liquidity_21_sessions')::numeric AS liq
 FROM scope3_market_internal.bolsai_pro_evidence e CROSS JOIN LATERAL jsonb_array_elements(e.payload->'monthly') x WHERE dataset='MONTHLY_PRICE'
), st_months AS (
 SELECT (x->>'date')::date AS d,date_trunc('month',(x->>'date')::date)::date AS m
 FROM scope3_market_internal.bolsai_pro_evidence e CROSS JOIN LATERAL jsonb_array_elements(e.payload->'monthly') x
 WHERE dataset='MONTHLY_BENCHMARK' AND ticker='IBOV' AND (x->>'date')::date>=date '2025-10-01' AND (x->>'date')::date<date '2026-12-01'
), st_ids AS (
 SELECT ticker,min(cnpj) AS cnpj FROM scope3_market_internal.asset_identity_links
 WHERE asset_type='stocks' AND identity_status IN ('CANDIDATE','ISIN_MATCH') GROUP BY ticker HAVING count(DISTINCT cnpj)=1
), st_closes AS (
 SELECT i.ticker,m.m,m.d,p.adj,prior.close,prior.liq,i.cnpj
 FROM st_ids i CROSS JOIN st_months m JOIN st_prices p ON p.ticker=i.ticker AND p.d=m.d
 JOIN st_prices prior ON prior.ticker=i.ticker AND prior.d>=m.m-interval '1 month' AND prior.d<m.m
 WHERE p.adj>0 AND prior.close>0 AND prior.liq>0
), st_reports AS MATERIALIZED (
 SELECT e.ticker,(x->>'reference_date')::date AS ref,x AS h
 FROM scope3_market_internal.bolsai_pro_evidence e CROSS JOIN LATERAL jsonb_array_elements(e.payload->'history') x
 WHERE dataset='HISTORICAL_FUNDAMENTALS'
), st_stock_snapshots AS MATERIALIZED (
 -- One snapshot per ranking date; exact month-end wins over legacy day 13.
 -- Pick before filtering VALID, so REVIEW cannot be replaced by older rows.
 SELECT DISTINCT s.batch_id,s.cutoff,(s.payload->>'ranking_date') IS NOT NULL AS aligned
 FROM scope3_market_internal.history_research_rows s JOIN scope3_market_internal.history_research_batches b USING(batch_id)
 WHERE b.kind='stocks' AND (s.payload->>'ranking_date' IS NULL OR s.payload->>'ranking_date'=(s.cutoff+1)::text)
), st_stock_snapshot_dates AS MATERIALIZED (
 SELECT m.d,snap.batch_id,snap.cutoff
 FROM (SELECT DISTINCT d FROM st_months) m
 JOIN LATERAL (
   SELECT batch_id,cutoff FROM st_stock_snapshots
   WHERE cutoff<m.d AND cutoff>=date_trunc('month',m.d)::date
   ORDER BY cutoff DESC,aligned DESC,batch_id
   LIMIT 1
 ) snap ON true
), st_official_reports AS MATERIALIZED (
 SELECT DISTINCT s.batch_id,s.cutoff,s.entity,s.reference_date,s.delivery_date,s.version,s.payload->>'accounting_layout' AS layout
 FROM scope3_market_internal.history_research_rows s JOIN scope3_market_internal.history_research_batches b USING(batch_id)
 WHERE b.kind='stocks'
 AND s.payload->>'accounting_status' = 'VALID'
 AND (s.payload->>'ranking_date' IS NULL OR s.payload->>'ranking_date'=(s.cutoff+1)::text)
), st_growth_reports AS MATERIALIZED (
 SELECT e.ticker,(x->>'reference_date')::date AS ref,x AS h
 FROM scope3_market_internal.bolsai_pro_evidence e CROSS JOIN LATERAL jsonb_array_elements(e.payload->'history') x
 WHERE dataset='GROWTH_HISTORY' OR (dataset='HISTORICAL_FUNDAMENTALS' AND NOT EXISTS (
   SELECT 1 FROM scope3_market_internal.bolsai_pro_evidence g WHERE g.dataset='GROWTH_HISTORY' AND g.ticker=e.ticker))
), st_growth AS MATERIALIZED (
 SELECT a.ticker,a.ref,
 CASE WHEN (a.h->>'net_income')::numeric>0 AND (b.h->>'net_income')::numeric>0
      THEN power((a.h->>'net_income')::numeric/(b.h->>'net_income')::numeric,.2)-1 END AS earnings_growth,
 CASE WHEN (a.h->>'net_revenue')::numeric>0 AND (b.h->>'net_revenue')::numeric>0
      THEN power((a.h->>'net_revenue')::numeric/(b.h->>'net_revenue')::numeric,.2)-1 END AS revenue_growth
 FROM st_growth_reports a JOIN st_growth_reports b ON b.ticker=a.ticker AND b.ref=a.ref-interval '5 years'
), st_dd AS MATERIALIZED (
 SELECT e.ticker,date_trunc('month',(x->>'date')::date)::date AS m,(x->>'queda_maximo')::numeric AS drawdown
 FROM scope3_market_internal.bolsai_pro_evidence e CROSS JOIN LATERAL jsonb_array_elements(e.payload->'monthly') x WHERE e.dataset='MONTHLY_DRAWDOWN'
), st_selected AS MATERIALIZED (
 SELECT DISTINCT ON (c.ticker,c.m) c.*,r.h,r.ref,o.layout
 FROM st_closes c JOIN st_reports r ON r.ticker=c.ticker AND r.ref<=c.d-(CASE WHEN extract(month from r.ref)=12 THEN 90 ELSE 45 END)
 JOIN st_stock_snapshot_dates sd ON sd.d=c.d
 JOIN st_official_reports o ON o.batch_id=sd.batch_id AND o.cutoff=sd.cutoff AND o.entity=c.cnpj AND o.reference_date=r.ref AND o.delivery_date<c.d
 ORDER BY c.ticker,c.m,r.ref DESC,o.delivery_date DESC,o.version DESC
), st_cash AS MATERIALIZED (
 SELECT e.ticker,(x->>'payment_date')::date AS paid,(x->>'value_per_share')::numeric AS amount,x->>'adjusted' AS adjusted
 FROM scope3_market_internal.bolsai_pro_evidence e CROSS JOIN LATERAL jsonb_array_elements(e.payload->'payments') x
 WHERE dataset='DIVIDENDS' AND x->>'type' IN ('Dividendo','JCP','Juros Sobre Capital Próprio','Juros sobre Capital Próprio') AND x->>'payment_date' IS NOT NULL
), st_dividends AS MATERIALIZED (
 SELECT s.ticker,s.m,sum(c.amount) AS amount,bool_and(c.adjusted='false' AND c.amount>0) AS valid
 FROM st_selected s JOIN st_cash c ON c.ticker=s.ticker AND c.paid<s.d AND c.paid>=s.d-interval '12 months'
 GROUP BY s.ticker,s.m
), st_metrics AS MATERIALIZED (
 SELECT s.m,s.ticker,s.liq,s.layout,s.close,
 (h->>'lpa')::numeric AS lpa,(h->>'vpa')::numeric AS vpa,
 s.close/nullif((h->>'lpa')::numeric,0) AS pl,s.close/nullif((h->>'vpa')::numeric,0) AS pvp,
 (h->>'ev_ebit')::numeric AS ev_ebit,(h->>'ev_ebitda')::numeric AS ev_ebitda,
 (h->>'roic')::numeric AS roic,(h->>'roe')::numeric AS roe,
 (h->>'net_margin')::numeric/100 AS margin,(h->>'net_debt_ebitda')::numeric AS debt_ebitda,
 (h->>'debt_equity')::numeric AS debt_equity,(h->>'dividend_payout')::numeric/100 AS payout,
 (h->>'shares_outstanding')::numeric*s.close AS market_cap,
 CASE WHEN d.valid THEN d.amount/s.close END AS dy,
 g.earnings_growth AS cagr,g.revenue_growth AS revenue_growth,st_dd.drawdown,
 (h->>'net_debt_equity')::numeric AS div_pat,(h->>'current_ratio')::numeric AS current_ratio
 FROM st_selected s LEFT JOIN st_dividends d ON d.ticker=s.ticker AND d.m=s.m
 LEFT JOIN st_growth g ON g.ticker=s.ticker AND g.ref=s.ref
 LEFT JOIN st_dd ON st_dd.ticker=s.ticker AND st_dd.m=s.m-interval '1 month'
), fi_prices AS (
 SELECT e.ticker,(x->>'date')::date AS d,(x->>'close')::numeric AS close,(x->>'adjusted_close')::numeric AS adj,(x->>'liquidity_21_sessions')::numeric AS liq
 FROM scope3_market_internal.bolsai_pro_evidence e CROSS JOIN LATERAL jsonb_array_elements(e.payload->'monthly') x WHERE dataset='MONTHLY_PRICE'
), fi_months AS (
 SELECT (x->>'date')::date AS d,date_trunc('month',(x->>'date')::date)::date AS m
 FROM scope3_market_internal.bolsai_pro_evidence e CROSS JOIN LATERAL jsonb_array_elements(e.payload->'monthly') x
 WHERE dataset='MONTHLY_BENCHMARK' AND ticker='IBOV' AND (x->>'date')::date>=date '2025-10-01' AND (x->>'date')::date<date '2026-12-01'
), fi_ids AS (
 SELECT DISTINCT ticker,cnpj,isin FROM scope3_market_internal.asset_identity_links WHERE asset_type='fiis' AND identity_status='ISIN_MATCH'
), fi_closes AS (
 SELECT i.ticker,m.m,p.d,p.adj,prior.close,prior.liq,i.cnpj,i.isin FROM fi_ids i CROSS JOIN fi_months m
 JOIN fi_prices p ON p.ticker=i.ticker AND p.d=m.d
 JOIN fi_prices prior ON prior.ticker=i.ticker AND prior.d>=m.m-interval '1 month' AND prior.d<m.m
 WHERE p.adj>0 AND prior.close>0 AND prior.liq>0
), fi_obs AS (
 SELECT c.*,r.vp FROM fi_closes c JOIN LATERAL (
 SELECT (r.payload->>'Valor_Patrimonial_Cotas')::numeric vp
 FROM scope3_market_internal.history_research_rows r JOIN scope3_market_internal.history_research_batches b USING(batch_id)
 WHERE b.kind='fiis' AND r.entity=c.cnpj AND r.payload->>'ISIN'=c.isin AND r.payload->>'book_value_status'='VALID'
 AND r.delivery_date<c.d AND r.cutoff<c.m+interval '2 months'
 ORDER BY r.reference_date DESC,r.delivery_date DESC,r.version DESC,r.cutoff DESC LIMIT 1
 ) r ON r.vp>0
), fi_divs AS (
 SELECT e.ticker,(x->>'payment_date')::date AS paid,(x->>'value_per_share')::numeric AS amount,x->>'adjusted' AS adjusted
 FROM scope3_market_internal.bolsai_pro_evidence e CROSS JOIN LATERAL jsonb_array_elements(e.payload->'payments') x
 WHERE dataset='DIVIDENDS' AND x->>'type'='Rendimento' AND x->>'payment_date' IS NOT NULL
), fi_signals AS (
 SELECT o.m,o.ticker,o.close/o.vp AS pvp,o.liq,sum(v.amount)/o.close AS dy
 FROM fi_obs o JOIN fi_divs v ON v.ticker=o.ticker AND v.paid<o.d AND v.paid>=o.d-interval '12 months'
 GROUP BY 1,2,3,4,o.close HAVING count(*)>=10 AND bool_and(v.adjusted='false' AND v.amount>0)
), fi_eligible AS (
 SELECT *,least(1,greatest(0,(log(10,liq)-4.7)/2.8)) AS quality,CASE WHEN dy<=.12 THEN 1 ELSE greatest(.1,1-(dy*100-12)/10) END AS sustain
 FROM fi_signals WHERE dy>0 AND dy<=.30 AND pvp>0
), 
stock_factors AS (
 SELECT m,ticker,(percent_rank() OVER(PARTITION BY m ORDER BY 1/pl)+percent_rank() OVER(PARTITION BY m ORDER BY roe)+percent_rank() OVER(PARTITION BY m ORDER BY least(dy,.12)))/3.0 AS fundamental
 FROM st_metrics WHERE layout='CURRENT_NONCURRENT' AND liq>=500000 AND pl>0 AND pvp>0 AND roe>0 AND dy BETWEEN 0 AND .30 AND current_ratio>=1
), fii_factors AS (
 SELECT m,ticker,(percent_rank() OVER(PARTITION BY m ORDER BY least(dy,.12))+percent_rank() OVER(PARTITION BY m ORDER BY -abs(pvp-.9))+percent_rank() OVER(PARTITION BY m ORDER BY liq))/3.0 AS fundamental
 FROM fi_eligible WHERE liq>=500000 AND pvp BETWEEN .6 AND 1.25 AND dy BETWEEN .04 AND .20
), candidates AS (
 SELECT s.kind,s.ticker,s.m,s.trailing6,s.trailing3,s.vol,c.hurdle,
 CASE WHEN s.kind='stocks' THEN st.fundamental WHEN s.kind='fiis' THEN fi.fundamental ELSE 0.5 END AS fundamental
 FROM signals s JOIN cash_signal c USING(m)
 LEFT JOIN stock_factors st ON s.kind='stocks' AND st.ticker=s.ticker AND st.m=s.m-interval '1 month'
 LEFT JOIN fii_factors fi ON s.kind='fiis' AND fi.ticker=s.ticker AND fi.m=s.m-interval '1 month'
 WHERE s.valid_returns=6 AND s.vol>0 AND s.liquidity>=500000
), valid AS (
 SELECT *,percent_rank() OVER(PARTITION BY kind,m ORDER BY (trailing6-hurdle)/vol) AS momentum
 FROM candidates WHERE fundamental IS NOT NULL
), coverage AS (
 SELECT kind,m,count(*) AS covered,count(*) FILTER(WHERE trailing6>hurdle AND trailing3>0) AS passing FROM valid GROUP BY 1,2
), ranked AS (
 SELECT *,row_number() OVER(PARTITION BY kind,m ORDER BY .5*fundamental+.5*momentum DESC,ticker) AS pos
 FROM valid WHERE trailing6>hurdle AND trailing3>0
), picks AS (SELECT * FROM ranked WHERE pos<=10), realised AS (
 SELECT p.kind,p.m,count(*) AS selected,count(b.price) FILTER(WHERE a.price IS NOT NULL) AS priced,sum(b.price/a.price) AS risky_sum
 FROM picks p LEFT JOIN series a ON a.kind=p.kind AND a.ticker=p.ticker AND a.m=p.m
 LEFT JOIN series b ON b.kind=p.kind AND b.ticker=p.ticker AND b.m=p.m+interval '1 month' GROUP BY 1,2
)
SELECT k.kind,to_char(d.m+interval '1 month','YYYY-MM') AS return_month,
 coalesce(c.covered,0) AS covered,coalesce(c.passing,0) AS passing,coalesce(r.selected,0) AS selected,
 round(i.cash_factor,10) AS cdi_factor,
 CASE WHEN coalesce(c.covered,0)<10 OR coalesce(r.selected,0)<>coalesce(r.priced,0) THEN NULL
 ELSE round((coalesce(r.risky_sum,0)/10+(10-coalesce(r.selected,0))*i.cash_factor/10)*(1-.002*coalesce(r.selected,0)/10),10) END AS hybrid_factor,
 CASE WHEN coalesce(c.covered,0)<10 OR coalesce(r.selected,0)<>coalesce(r.priced,0) THEN NULL
 ELSE round(i.cash_factor+(c.passing::numeric/c.covered)*((coalesce(r.risky_sum,0)/10+(10-coalesce(r.selected,0))*i.cash_factor/10)*(1-.002*coalesce(r.selected,0)/10)-i.cash_factor),10) END AS scaled_factor
 FROM (VALUES ('stocks'),('fiis'),('etfs')) k(kind) CROSS JOIN decisions d JOIN intervals i ON i.m=d.m
 LEFT JOIN coverage c ON c.kind=k.kind AND c.m=d.m LEFT JOIN realised r ON r.kind=k.kind AND r.m=d.m ORDER BY k.kind,d.m