-- Experimental stock comparison, not a point-in-time verified total return.
-- Vendor quarterly ratios are retrospective. Use 45-day interim/90-day annual lag plus CVM filing
-- corroboration, candidate identity, and prior-month price/liquidity.
WITH prices AS MATERIALIZED (
 SELECT e.ticker,(x->>'date')::date AS d,(x->>'close')::numeric AS close,(x->>'adjusted_close')::numeric AS adj,(x->>'liquidity_21_sessions')::numeric AS liq
 FROM scope3_market_internal.bolsai_pro_evidence e CROSS JOIN LATERAL jsonb_array_elements(e.payload->'monthly') x WHERE dataset='MONTHLY_PRICE'
), months AS (
 SELECT (x->>'date')::date AS d,date_trunc('month',(x->>'date')::date)::date AS m
 FROM scope3_market_internal.bolsai_pro_evidence e CROSS JOIN LATERAL jsonb_array_elements(e.payload->'monthly') x
 WHERE dataset='MONTHLY_BENCHMARK' AND ticker='IBOV' AND (x->>'date')::date>=date_trunc('month',now() AT TIME ZONE 'America/Sao_Paulo')-interval '13 months' AND (x->>'date')::date<date_trunc('month',now() AT TIME ZONE 'America/Sao_Paulo')
), ids AS (
 SELECT ticker,min(cnpj) AS cnpj FROM scope3_market_internal.asset_identity_links
 WHERE asset_type='stocks' AND identity_status IN ('CANDIDATE','ISIN_MATCH') GROUP BY ticker HAVING count(DISTINCT cnpj)=1
), closes AS (
 SELECT i.ticker,m.m,m.d,p.adj,prior.close,prior.liq,i.cnpj
 FROM ids i CROSS JOIN months m JOIN prices p ON p.ticker=i.ticker AND p.d=m.d
 JOIN prices prior ON prior.ticker=i.ticker AND prior.d>=m.m-interval '1 month' AND prior.d<m.m
 WHERE p.adj>0 AND prior.close>0 AND prior.liq>0
), reports AS MATERIALIZED (
 SELECT e.ticker,(x->>'reference_date')::date AS ref,x AS h
 FROM scope3_market_internal.bolsai_pro_evidence e CROSS JOIN LATERAL jsonb_array_elements(e.payload->'history') x
 WHERE dataset='HISTORICAL_FUNDAMENTALS'
), stock_snapshots AS MATERIALIZED (
 -- One snapshot per ranking date; exact month-end wins over legacy day 13.
 -- Pick before filtering VALID, so REVIEW cannot be replaced by older rows.
 SELECT DISTINCT s.batch_id,s.cutoff,(s.payload->>'ranking_date') IS NOT NULL AS aligned
 FROM scope3_market_internal.history_research_rows s JOIN scope3_market_internal.history_research_batches b USING(batch_id)
 WHERE b.kind='stocks' AND (s.payload->>'ranking_date' IS NULL OR s.payload->>'ranking_date'=(s.cutoff+1)::text)
), stock_snapshot_dates AS MATERIALIZED (
 SELECT m.d,snap.batch_id,snap.cutoff
 FROM (SELECT DISTINCT d FROM months) m
 JOIN LATERAL (
   SELECT batch_id,cutoff FROM stock_snapshots
   WHERE cutoff<m.d AND cutoff>=date_trunc('month',m.d)::date
   ORDER BY cutoff DESC,aligned DESC,batch_id
   LIMIT 1
 ) snap ON true
), official_reports AS MATERIALIZED (
 SELECT DISTINCT s.batch_id,s.cutoff,s.entity,s.reference_date,s.delivery_date,s.version,s.payload->>'accounting_layout' AS layout
 FROM scope3_market_internal.history_research_rows s JOIN scope3_market_internal.history_research_batches b USING(batch_id)
 WHERE b.kind='stocks'
 AND s.payload->>'accounting_status' = 'VALID'
 AND (s.payload->>'ranking_date' IS NULL OR s.payload->>'ranking_date'=(s.cutoff+1)::text)
), growth_reports AS MATERIALIZED (
 SELECT e.ticker,(x->>'reference_date')::date AS ref,x AS h
 FROM scope3_market_internal.bolsai_pro_evidence e CROSS JOIN LATERAL jsonb_array_elements(e.payload->'history') x
 WHERE dataset='GROWTH_HISTORY' OR (dataset='HISTORICAL_FUNDAMENTALS' AND NOT EXISTS (
   SELECT 1 FROM scope3_market_internal.bolsai_pro_evidence g WHERE g.dataset='GROWTH_HISTORY' AND g.ticker=e.ticker))
), growth AS MATERIALIZED (
 SELECT a.ticker,a.ref,
 CASE WHEN (a.h->>'net_income')::numeric>0 AND (b.h->>'net_income')::numeric>0
      THEN power((a.h->>'net_income')::numeric/(b.h->>'net_income')::numeric,.2)-1 END AS earnings_growth,
 CASE WHEN (a.h->>'net_revenue')::numeric>0 AND (b.h->>'net_revenue')::numeric>0
      THEN power((a.h->>'net_revenue')::numeric/(b.h->>'net_revenue')::numeric,.2)-1 END AS revenue_growth
 FROM growth_reports a JOIN growth_reports b ON b.ticker=a.ticker AND b.ref=a.ref-interval '5 years'
), dd AS MATERIALIZED (
 SELECT e.ticker,date_trunc('month',(x->>'date')::date)::date AS m,(x->>'queda_maximo')::numeric AS drawdown
 FROM scope3_market_internal.bolsai_pro_evidence e CROSS JOIN LATERAL jsonb_array_elements(e.payload->'monthly') x WHERE e.dataset='MONTHLY_DRAWDOWN'
), selected AS MATERIALIZED (
 SELECT DISTINCT ON (c.ticker,c.m) c.*,r.h,r.ref,o.layout
 FROM closes c JOIN reports r ON r.ticker=c.ticker AND r.ref<=c.d-(CASE WHEN extract(month from r.ref)=12 THEN 90 ELSE 45 END)
 JOIN stock_snapshot_dates sd ON sd.d=c.d
 JOIN official_reports o ON o.batch_id=sd.batch_id AND o.cutoff=sd.cutoff AND o.entity=c.cnpj AND o.reference_date=r.ref AND o.delivery_date<c.d
 ORDER BY c.ticker,c.m,r.ref DESC,o.delivery_date DESC,o.version DESC
), cash AS MATERIALIZED (
 SELECT e.ticker,(x->>'payment_date')::date AS paid,(x->>'value_per_share')::numeric AS amount,x->>'adjusted' AS adjusted
 FROM scope3_market_internal.bolsai_pro_evidence e CROSS JOIN LATERAL jsonb_array_elements(e.payload->'payments') x
 WHERE dataset='DIVIDENDS' AND x->>'type' IN ('Dividendo','JCP','Juros Sobre Capital Próprio','Juros sobre Capital Próprio') AND x->>'payment_date' IS NOT NULL
), dividends AS MATERIALIZED (
 SELECT s.ticker,s.m,sum(c.amount) AS amount,bool_and(c.adjusted='false' AND c.amount>0) AS valid
 FROM selected s JOIN cash c ON c.ticker=s.ticker AND c.paid<s.d AND c.paid>=s.d-interval '12 months'
 GROUP BY s.ticker,s.m
), metrics AS MATERIALIZED (
 SELECT s.m,s.ticker,s.liq,s.layout,s.close,
 (h->>'lpa')::numeric AS lpa,(h->>'vpa')::numeric AS vpa,
 s.close/nullif((h->>'lpa')::numeric,0) AS pl,s.close/nullif((h->>'vpa')::numeric,0) AS pvp,
 (h->>'ev_ebit')::numeric AS ev_ebit,(h->>'ev_ebitda')::numeric AS ev_ebitda,
 (h->>'roic')::numeric AS roic,(h->>'roe')::numeric AS roe,
 (h->>'net_margin')::numeric/100 AS margin,(h->>'net_debt_ebitda')::numeric AS debt_ebitda,
 (h->>'debt_equity')::numeric AS debt_equity,(h->>'dividend_payout')::numeric/100 AS payout,
 (h->>'shares_outstanding')::numeric*s.close AS market_cap,
 CASE WHEN d.valid THEN d.amount/s.close END AS dy,
 g.earnings_growth AS cagr,g.revenue_growth AS revenue_growth,dd.drawdown,
 (h->>'net_debt_equity')::numeric AS div_pat,(h->>'current_ratio')::numeric AS current_ratio
 FROM selected s LEFT JOIN dividends d ON d.ticker=s.ticker AND d.m=s.m
 LEFT JOIN growth g ON g.ticker=s.ticker AND g.ref=s.ref
 LEFT JOIN dd ON dd.ticker=s.ticker AND dd.m=s.m-interval '1 month'
), spreadsheet_magic AS (
 SELECT m,ticker,-(rank() OVER(PARTITION BY m ORDER BY ev_ebit)+rank() OVER(PARTITION BY m ORDER BY roic DESC)) AS score,liq
 FROM metrics WHERE ev_ebit>0 AND roic>0
), spreadsheet_graham AS (
 SELECT m,ticker,-(rank() OVER(PARTITION BY m ORDER BY pl)+rank() OVER(PARTITION BY m ORDER BY pvp)) AS score,liq
 FROM metrics WHERE pl>0 AND pvp>0
), greenblatt AS (
 SELECT m,ticker,-(rank() OVER(PARTITION BY m ORDER BY ev_ebit)+rank() OVER(PARTITION BY m ORDER BY roic DESC)) AS score,liq
 FROM metrics WHERE ev_ebit>0 AND roic>0 AND layout IS NOT NULL AND layout<>'FINANCIAL'
), value_rank AS (
 SELECT m,ticker,-(rank() OVER(PARTITION BY m ORDER BY ev_ebitda)+rank() OVER(PARTITION BY m ORDER BY pvp)) AS score,liq
 FROM metrics WHERE ev_ebitda>0 AND pvp>0
), quality AS (
 SELECT m,ticker,-(rank() OVER(PARTITION BY m ORDER BY roe DESC)+rank() OVER(PARTITION BY m ORDER BY roic DESC)) AS score,liq
 FROM metrics WHERE margin>.10 AND debt_ebitda<2 AND roe IS NOT NULL AND roic IS NOT NULL
), growth_magic AS (
 SELECT m,ticker,-(rank() OVER(PARTITION BY m ORDER BY ev_ebit)+rank() OVER(PARTITION BY m ORDER BY roic DESC)+rank() OVER(PARTITION BY m ORDER BY cagr DESC)) AS score,liq
 FROM metrics WHERE ev_ebit>0 AND roic>0 AND cagr IS NOT NULL
), cheap AS (
 SELECT m,ticker,-(rank() OVER(PARTITION BY m ORDER BY drawdown)+rank() OVER(PARTITION BY m ORDER BY pl)+rank() OVER(PARTITION BY m ORDER BY pvp)) AS score,liq
 FROM metrics WHERE drawdown IS NOT NULL AND pl>0 AND pvp>0
), solid AS (
 SELECT m,ticker,-(rank() OVER(PARTITION BY m ORDER BY div_pat)+rank() OVER(PARTITION BY m ORDER BY current_ratio DESC)+rank() OVER(PARTITION BY m ORDER BY cagr DESC)) AS score,liq
 FROM metrics WHERE div_pat IS NOT NULL AND current_ratio IS NOT NULL AND cagr IS NOT NULL
), mix AS (
 SELECT m,ticker,-(rank() OVER(PARTITION BY m ORDER BY pl)+rank() OVER(PARTITION BY m ORDER BY pvp)+rank() OVER(PARTITION BY m ORDER BY current_ratio DESC)+rank() OVER(PARTITION BY m ORDER BY roe DESC)+rank() OVER(PARTITION BY m ORDER BY cagr DESC)) AS score,liq
 FROM metrics WHERE pl>0 AND pvp>0 AND current_ratio IS NOT NULL AND roe IS NOT NULL AND cagr IS NOT NULL
), income_growth AS (
 SELECT m,ticker,-(rank() OVER(PARTITION BY m ORDER BY cagr DESC)+rank() OVER(PARTITION BY m ORDER BY dy DESC)) AS score,liq
 FROM metrics WHERE cagr IS NOT NULL AND dy BETWEEN 0 AND .30
), ai_base AS (
 SELECT m,ticker,lpa/close AS ey,vpa/close AS byield,1/ev_ebit AS ebit_yield,
 roic,margin,cagr,revenue_growth,div_pat,current_ratio,dy
 FROM metrics WHERE layout='CURRENT_NONCURRENT' AND liq>=500000 AND lpa>0 AND vpa>0 AND ev_ebit>0
 AND roic>0 AND roic<=300 AND current_ratio>0 AND div_pat BETWEEN -10 AND 10 AND cagr BETWEEN -1 AND 5
 AND revenue_growth BETWEEN -1 AND 5 AND margin BETWEEN -1 AND 1 AND dy BETWEEN 0 AND .30
), ai_factors AS (
 SELECT m,ticker,dy,
 (rank() OVER(PARTITION BY m ORDER BY ey)+(count(*) OVER(PARTITION BY m,ey)-1)/2.0-.5)/count(*) OVER(PARTITION BY m) AS ey_rank,
 (rank() OVER(PARTITION BY m ORDER BY byield)+(count(*) OVER(PARTITION BY m,byield)-1)/2.0-.5)/count(*) OVER(PARTITION BY m) AS by_rank,
 (rank() OVER(PARTITION BY m ORDER BY ebit_yield)+(count(*) OVER(PARTITION BY m,ebit_yield)-1)/2.0-.5)/count(*) OVER(PARTITION BY m) AS ebit_rank,
 (rank() OVER(PARTITION BY m ORDER BY roic)+(count(*) OVER(PARTITION BY m,roic)-1)/2.0-.5)/count(*) OVER(PARTITION BY m) AS roic_rank,
 (rank() OVER(PARTITION BY m ORDER BY margin)+(count(*) OVER(PARTITION BY m,margin)-1)/2.0-.5)/count(*) OVER(PARTITION BY m) AS margin_rank,
 (rank() OVER(PARTITION BY m ORDER BY cagr)+(count(*) OVER(PARTITION BY m,cagr)-1)/2.0-.5)/count(*) OVER(PARTITION BY m) AS growth_rank,
 (rank() OVER(PARTITION BY m ORDER BY revenue_growth)+(count(*) OVER(PARTITION BY m,revenue_growth)-1)/2.0-.5)/count(*) OVER(PARTITION BY m) AS revenue_rank,
 (rank() OVER(PARTITION BY m ORDER BY div_pat DESC)+(count(*) OVER(PARTITION BY m,div_pat)-1)/2.0-.5)/count(*) OVER(PARTITION BY m) AS debt_rank,
 (rank() OVER(PARTITION BY m ORDER BY current_ratio)+(count(*) OVER(PARTITION BY m,current_ratio)-1)/2.0-.5)/count(*) OVER(PARTITION BY m) AS liquidity_rank
 FROM ai_base
), ai_pillars AS (
 SELECT m,ticker,.4*ey_rank+.3*by_rank+.3*ebit_rank AS value,
 .75*roic_rank+.25*margin_rank AS quality,.8*growth_rank+.2*revenue_rank AS growth,
 .65*debt_rank+.35*liquidity_rank AS safety,
 .65*least(1,dy/.10)*(1-least(.20,greatest(0,dy-.10))/.20) AS income
 FROM ai_factors
), scores AS (
 SELECT m,ticker,'planilha:magic' AS model,score FROM spreadsheet_magic WHERE liq>=500000
 UNION ALL SELECT m,ticker,'planilha:greenblatt',score FROM spreadsheet_magic WHERE liq>=500000
 UNION ALL SELECT m,ticker,'planilha:graham',score FROM spreadsheet_graham WHERE liq>=500000
 UNION ALL SELECT m,ticker,'teorico:greenblatt',score FROM greenblatt WHERE liq>=500000
 UNION ALL SELECT m,ticker,'teorico:valor',score FROM value_rank WHERE liq>=500000
 UNION ALL SELECT m,ticker,'teorico:rentabilidade',score FROM quality WHERE liq>=500000
 UNION ALL SELECT m,ticker,'teorico:graham',sqrt(22.5*lpa*vpa)/close-1 FROM metrics WHERE liq>=500000 AND pl>0 AND pl<=15 AND pvp>0 AND pvp<=1.5 AND lpa>0 AND vpa>0
 UNION ALL SELECT m,ticker,'teorico:bazin',dy/.06-1 FROM metrics WHERE liq>=500000 AND debt_equity<.5 AND dy>.06 AND dy<=.30
 UNION ALL SELECT m,ticker,'teorico:dividendos',dy FROM metrics WHERE liq>=500000 AND dy>.06 AND dy<=.30 AND payout BETWEEN .30 AND .80
 UNION ALL SELECT m,ticker,'teorico:gordon',dy/.07-1 FROM metrics WHERE liq>=500000 AND dy>.07 AND dy<=.30
 UNION ALL SELECT m,ticker,'planilha:magic_lucros',score FROM growth_magic WHERE liq>=500000
 UNION ALL SELECT m,ticker,'planilha:baratas',score FROM cheap WHERE liq>=500000
 UNION ALL SELECT m,ticker,'planilha:solidas',score FROM solid WHERE liq>=500000
 UNION ALL SELECT m,ticker,'planilha:mix',score FROM mix WHERE liq>=500000
 UNION ALL SELECT m,ticker,'planilha:dividendos',score FROM income_growth WHERE liq>=500000
 UNION ALL SELECT m,ticker,'teorico:crescimento',-pl/(cagr*100) FROM metrics WHERE liq>=500000 AND pl>0 AND cagr>0
 UNION ALL SELECT m,ticker,'estrategia_ia',round(100*(.90*(.30*value+.25*quality+.15*growth+.20*safety+.10*income)+.10*least(value,quality,growth,safety,income)),2) FROM ai_pillars
 UNION ALL SELECT m,ticker,'teorico:small_caps',-pl FROM metrics WHERE liq>=500000 AND market_cap>0 AND market_cap<2000000000 AND pl>0
), ranked AS (
 SELECT *,row_number() OVER(PARTITION BY model,m ORDER BY score DESC,ticker) AS pos,count(*) OVER(PARTITION BY model,m) AS universe FROM scores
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