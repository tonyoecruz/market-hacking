-- Exploratory historical B3 ETF rankings across 12m and 36m windows (+ 7m D+1 walk-forward warmup).
-- Universe: unambiguous B3 ETFs in public.etfs / B3 catalog with verified MONTHLY_PRICE and active D+1 session trading up to signal date (zero look-ahead).
-- Static B3 regulamento admin-fee and income-mandate catalog; fixed 13.75% Sharpe hurdle matches etfs_engine.py.
WITH catalog(ticker, admin_fee, income_tier, is_crypto) AS (
 VALUES
  ('PIBB11', 0.059::numeric, 0, false),
  ('BOVA11', 0.100::numeric, 0, false),
  ('BOVV11', 0.100::numeric, 0, false),
  ('BOVB11', 0.100::numeric, 0, false),
  ('BOVX11', 0.150::numeric, 0, false),
  ('LFTS11', 0.190::numeric, 2, false),
  ('NTNS11', 0.190::numeric, 2, false),
  ('BRAX11', 0.200::numeric, 0, false),
  ('B5P211', 0.200::numeric, 2, false),
  ('B5MB11', 0.200::numeric, 2, false),
  ('IMBB11', 0.200::numeric, 2, false),
  ('IRFM11', 0.200::numeric, 2, false),
  ('SPXB11', 0.200::numeric, 0, false),
  ('SPXI11', 0.210::numeric, 0, false),
  ('IVVB11', 0.230::numeric, 0, false),
  ('IMAB11', 0.250::numeric, 2, false),
  ('IB5M11', 0.250::numeric, 2, false),
  ('WRLD11', 0.300::numeric, 0, false),
  ('ACWI11', 0.300::numeric, 0, false),
  ('NASD11', 0.300::numeric, 0, false),
  ('GOLD11', 0.300::numeric, 0, false),
  ('XFIX11', 0.300::numeric, 2, false),
  ('EURP11', 0.300::numeric, 0, false),
  ('XINA11', 0.300::numeric, 0, false),
  ('ASIA11', 0.300::numeric, 0, false),
  ('EMRG11', 0.300::numeric, 0, false),
  ('USDB11', 0.300::numeric, 2, false),
  ('TECK11', 0.300::numeric, 0, false),
  ('ECOO11', 0.380::numeric, 0, false),
  ('ISUS11', 0.400::numeric, 0, false),
  ('DIVO11', 0.500::numeric, 2, false),
  ('BBSD11', 0.500::numeric, 2, false),
  ('NDIV11', 0.500::numeric, 1, false),
  ('DIVD11', 0.500::numeric, 1, false),
  ('TEVA11', 0.500::numeric, 2, false),
  ('SMAL11', 0.500::numeric, 0, false),
  ('SMLL11', 0.500::numeric, 0, false),
  ('FIND11', 0.500::numeric, 0, false),
  ('GOVE11', 0.500::numeric, 0, false),
  ('MATB11', 0.500::numeric, 0, false),
  ('CMDB11', 0.500::numeric, 0, false),
  ('USTK11', 0.600::numeric, 0, false),
  ('DNAI11', 0.600::numeric, 0, false),
  ('GOUL11', 0.600::numeric, 0, false),
  ('HASH11', 0.300::numeric, 0, true),
  ('BITH11', 0.300::numeric, 0, true),
  ('QBTC11', 0.750::numeric, 0, true),
  ('QETH11', 0.750::numeric, 0, true),
  ('ETHE11', 0.750::numeric, 0, true),
  ('CRPT11', 0.750::numeric, 0, true),
  ('DEFI11', 0.750::numeric, 0, true),
  ('QDFI11', 0.750::numeric, 0, true)
), non_etfs AS MATERIALIZED (
 SELECT upper(trim(ticker)) AS ticker FROM public.stocks WHERE market='BR'
 UNION
 SELECT upper(trim(ticker)) AS ticker FROM public.fiis WHERE market='BR'
), ids AS MATERIALIZED (
 SELECT src.ticker,
  max(src.empresa) AS empresa,
  min(c.admin_fee) AS admin_fee,
  max(coalesce(c.income_tier, 0)) AS catalog_income_tier,
  bool_or(coalesce(c.is_crypto, false)) OR coalesce(max(lower(src.empresa)) ~ 'cripto|crypto|bitcoin|ethereum|defi|hashdex|qr cme', false) AS is_crypto
 FROM (
  SELECT upper(trim(e.ticker)) AS ticker, coalesce(e.empresa, '') AS empresa
  FROM public.etfs e WHERE e.market='BR'
  UNION ALL
  SELECT c2.ticker, '' FROM catalog c2
 ) src
 LEFT JOIN catalog c ON c.ticker=src.ticker
 WHERE src.ticker ~ '^[A-Z0-9]{4,12}$'
   AND NOT EXISTS (SELECT 1 FROM non_etfs n WHERE n.ticker=src.ticker)
   AND EXISTS (SELECT 1 FROM scope3_market_internal.bolsai_pro_evidence bp WHERE bp.dataset='MONTHLY_PRICE' AND bp.ticker=src.ticker)
 GROUP BY src.ticker
), months AS MATERIALIZED (
 SELECT (x->>'date')::date AS d, date_trunc('month',(x->>'date')::date)::date AS m
 FROM scope3_market_internal.bolsai_pro_evidence e
 CROSS JOIN LATERAL jsonb_array_elements(e.payload->'monthly') x
 WHERE e.dataset='MONTHLY_BENCHMARK' AND e.ticker='IBOV'
   AND (x->>'date')::date >= date_trunc('month',now() AT TIME ZONE 'America/Sao_Paulo') - interval '44 months'
   AND (x->>'date')::date < date_trunc('month',now() AT TIME ZONE 'America/Sao_Paulo')
), prices AS MATERIALIZED (
 SELECT e.ticker,
  (x->>'date')::date AS d,
  (x->>'close')::numeric AS close,
  (x->>'adjusted_close')::numeric AS adj,
  (x->>'liquidity_21_sessions')::numeric AS liq
 FROM scope3_market_internal.bolsai_pro_evidence e
 JOIN ids USING(ticker)
 CROSS JOIN LATERAL jsonb_array_elements(e.payload->'monthly') x
 WHERE e.dataset='MONTHLY_PRICE'
), ibov_exec AS MATERIALIZED (
 SELECT CASE WHEN kv.key ~ '^[0-9]{4}-[0-9]{2}$' THEN to_date(kv.key || '-01','YYYY-MM-DD') END AS m,
  nullif(kv.value->'first'->>'date','')::date AS first_d,
  nullif(kv.value->'last'->>'date','')::date AS last_d
 FROM scope3_market_internal.bolsai_pro_evidence e
 CROSS JOIN LATERAL jsonb_each(e.payload->'months') kv
 WHERE e.dataset='EXECUTION_SESSIONS' AND e.ticker='IBOV' AND kv.key ~ '^[0-9]{4}-[0-9]{2}$'
), asset_exec AS MATERIALIZED (
 SELECT e.ticker, ib.m
 FROM scope3_market_internal.bolsai_pro_evidence e
 JOIN ids USING(ticker)
 CROSS JOIN LATERAL jsonb_each(e.payload->'months') kv
 JOIN ibov_exec ib ON ib.m = CASE WHEN kv.key ~ '^[0-9]{4}-[0-9]{2}$' THEN to_date(kv.key || '-01','YYYY-MM-DD') END
 WHERE e.dataset='EXECUTION_SESSIONS'
   AND kv.key ~ '^[0-9]{4}-[0-9]{2}$'
   AND nullif(kv.value->'first'->>'date','')::date = ib.first_d
   AND coalesce((kv.value->'first'->>'traded')::boolean, false)
   AND nullif(kv.value->'last'->>'date','')::date = ib.last_d
   AND coalesce((kv.value->'last'->>'traded')::boolean, false)
), divs AS MATERIALIZED (
 SELECT e.ticker,
  CASE WHEN (x->>'payment_date') ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}' THEN substring(x->>'payment_date',1,10)::date END AS paid,
  nullif(x->>'value_per_share','')::numeric AS amount
 FROM scope3_market_internal.bolsai_pro_evidence e
 JOIN ids USING(ticker)
 CROSS JOIN LATERAL jsonb_array_elements(e.payload->'payments') x
 WHERE e.dataset='DIVIDENDS'
   AND lower(coalesce(x->>'type','')) IN ('rendimento','dividendo')
   AND lower(coalesce(x->>'adjusted','false')) = 'false'
   AND (x->>'payment_date') ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}'
   AND nullif(x->>'value_per_share','')::numeric > 0
), history AS MATERIALIZED (
 SELECT p.ticker, p.d, p.close, p.adj, p.liq,
  date_trunc('month',p.d)::date AS m,
  lag(p.adj) OVER(PARTITION BY p.ticker ORDER BY p.d) AS prev_adj,
  lag(date_trunc('month',p.d)::date) OVER(PARTITION BY p.ticker ORDER BY p.d) AS prev_month
 FROM prices p
 WHERE p.adj > 0 AND p.close > 0
), raw_signals AS MATERIALIZED (
 SELECT i.ticker, i.empresa, i.admin_fee, i.catalog_income_tier, i.is_crypto,
  m.m, m.d AS signal_d,
  max(h.adj) FILTER(WHERE h.m = m.m - interval '1 month') / nullif(max(h.adj) FILTER(WHERE h.m = m.m - interval '13 months'), 0) - 1 AS price_return,
  max(h.close) FILTER(WHERE h.m = m.m - interval '1 month') AS close_m1,
  max(h.close) FILTER(WHERE h.m = m.m - interval '13 months') AS close_m13,
  max(h.adj / h.close) FILTER(WHERE h.m = m.m - interval '1 month') AS ratio_m1,
  max(h.adj / h.close) FILTER(WHERE h.m = m.m - interval '13 months') AS ratio_m13,
  stddev_samp(h.adj / h.prev_adj - 1) FILTER(WHERE h.m >= m.m - interval '12 months' AND h.prev_month = h.m - interval '1 month') * sqrt(12) AS vol,
  count(DISTINCT h.m) AS observations,
  count(*) FILTER(WHERE h.m >= m.m - interval '12 months' AND h.prev_month = h.m - interval '1 month') AS valid_returns,
  max(h.liq) FILTER(WHERE h.m = m.m - interval '1 month') AS liquidity,
  min(h.liq) FILTER(WHERE h.m >= m.m - interval '12 months') AS min_liq_12m,
  (SELECT count(*) FROM ibov_exec ib WHERE ib.m >= m.m - interval '12 months' AND ib.m <= m.m) AS ibov_exec_months,
  (SELECT count(*) FROM asset_exec ae WHERE ae.ticker = i.ticker AND ae.m >= m.m - interval '12 months' AND ae.m <= m.m) AS asset_exec_months,
  coalesce((SELECT sum(dv.amount) FROM divs dv WHERE dv.ticker = i.ticker AND dv.paid >= m.d - interval '12 months' AND dv.paid < m.d), 0) AS div_12m
 FROM ids i
 CROSS JOIN months m
 JOIN history h ON h.ticker = i.ticker AND h.m >= m.m - interval '13 months' AND h.m < m.m
 JOIN prices execution ON execution.ticker = i.ticker AND execution.d = m.d AND execution.adj > 0 AND execution.close > 0
 GROUP BY i.ticker, i.empresa, i.admin_fee, i.catalog_income_tier, i.is_crypto, m.m, m.d
), base_signals AS MATERIALIZED (
 SELECT s.*,
  (s.asset_exec_months = s.ibov_exec_months) AS strict_exec,
  CASE
   WHEN s.div_12m > 0 AND s.close_m13 > 0 AND s.ratio_m13 > 0 AND abs(s.ratio_m1 / s.ratio_m13 - 1) <= 0.000001
   THEN s.price_return + least(0.30, s.div_12m / s.close_m13)
   ELSE s.price_return
  END AS trailing_return,
  CASE
   WHEN s.div_12m > 0 AND s.close_m1 > 0 AND (s.div_12m / s.close_m1) <= 0.30
   THEN s.div_12m / s.close_m1
   ELSE 0::numeric
  END AS dy_12m
 FROM raw_signals s
 WHERE s.observations = 13 AND s.valid_returns = 12 AND s.liquidity > 0 AND s.vol > 0 AND s.price_return IS NOT NULL
), pool_counts AS MATERIALIZED (
 SELECT m,
  count(*) FILTER(WHERE strict_exec AND liquidity >= 200000 AND coalesce(min_liq_12m, liquidity) >= 50000) AS n_strict_high,
  count(*) FILTER(WHERE strict_exec AND liquidity >= 50000) AS n_strict_mid,
  count(*) FILTER(WHERE strict_exec) AS n_strict_any
 FROM base_signals
 GROUP BY m
), eligible AS MATERIALIZED (
 SELECT b.*,
  (b.trailing_return - 0.1375) / b.vol AS sharpe_ratio,
  CASE
   WHEN b.dy_12m > 0 THEN 2
   WHEN b.catalog_income_tier >= 1 OR lower(b.empresa) ~ 'dividend|idiv|renda|ima-b|imab|irf-m|irfm|ifix|tesouro|debênt|debent|juros|ipca|selic|cdi' THEN 1
   ELSE 0
  END AS income_group
 FROM base_signals b
 JOIN pool_counts pc USING(m)
 WHERE CASE
  WHEN pc.n_strict_high >= 12 THEN b.strict_exec AND b.liquidity >= 200000 AND coalesce(b.min_liq_12m, b.liquidity) >= 50000
  WHEN pc.n_strict_mid >= 10 THEN b.strict_exec AND b.liquidity >= 50000
  WHEN pc.n_strict_any >= 10 THEN b.strict_exec
  ELSE true
 END
), ai_scored AS MATERIALIZED (
 SELECT m, ticker,
  0.25 * ((rank() OVER(PARTITION BY m ORDER BY is_crypto ASC, coalesce(admin_fee, 0.750) DESC) - 0.5) / count(*) OVER(PARTITION BY m) * 100)
  + 0.30 * ((rank() OVER(PARTITION BY m ORDER BY sharpe_ratio ASC) - 0.5) / count(*) OVER(PARTITION BY m) * 100)
  + 0.20 * ((rank() OVER(PARTITION BY m ORDER BY trailing_return ASC) - 0.5) / count(*) OVER(PARTITION BY m) * 100)
  + 0.15 * ((rank() OVER(PARTITION BY m ORDER BY liquidity ASC) - 0.5) / count(*) OVER(PARTITION BY m) * 100)
  + 0.10 * ((rank() OVER(PARTITION BY m ORDER BY vol DESC) - 0.5) / count(*) OVER(PARTITION BY m) * 100) AS ai_score
 FROM eligible
), ranked AS (
 SELECT 'boglehead' AS model, m, ticker,
  row_number() OVER(PARTITION BY m ORDER BY is_crypto ASC, coalesce(admin_fee, 0.990) ASC, liquidity DESC, ticker ASC) AS pos
 FROM eligible
 UNION ALL
 SELECT 'sharpe' AS model, m, ticker,
  row_number() OVER(PARTITION BY m ORDER BY sharpe_ratio DESC, liquidity DESC, ticker ASC) AS pos
 FROM eligible
 UNION ALL
 SELECT 'momentum' AS model, m, ticker,
  row_number() OVER(PARTITION BY m ORDER BY trailing_return DESC, liquidity DESC, ticker ASC) AS pos
 FROM eligible
 UNION ALL
 SELECT 'renda_etf' AS model, m, ticker,
  row_number() OVER(
   PARTITION BY m
   ORDER BY income_group DESC,
    dy_12m DESC,
    CASE WHEN income_group >= 1 THEN trailing_return / greatest(vol, 0.02) END DESC NULLS LAST,
    is_crypto ASC,
    vol ASC,
    trailing_return DESC,
    liquidity DESC,
    ticker ASC
  ) AS pos
 FROM eligible
 UNION ALL
 SELECT 'estrategia_ia' AS model, m, ticker,
  row_number() OVER(PARTITION BY m ORDER BY ai_score DESC, ticker ASC) AS pos
 FROM ai_scored
)
SELECT model,
 to_char(m,'YYYY-MM') AS month,
 array_agg(ticker ORDER BY pos) FILTER(WHERE pos <= 10) AS picks,
 count(*) AS eligible
FROM ranked
GROUP BY model, m
ORDER BY model, m
