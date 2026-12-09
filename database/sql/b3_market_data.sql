-- Private, unadjusted spot-market history. No change to existing production tables.
CREATE TABLE IF NOT EXISTS scope3_market_internal.b3_history_sessions (
 trading_date date PRIMARY KEY,
 row_count integer NOT NULL CHECK(row_count>0),
 session_sha256 text NOT NULL CHECK(session_sha256 ~ '^[0-9a-f]{64}$'),
 file_sha256 text NOT NULL CHECK(file_sha256 ~ '^[0-9a-f]{64}$'),
 source text NOT NULL CHECK(source='B3_COTAHIST_AUTHORIZED_FILE'),
 imported_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS scope3_market_internal.b3_history_quotes (
 trading_date date NOT NULL REFERENCES scope3_market_internal.b3_history_sessions(trading_date),
 ticker text NOT NULL, isin text NOT NULL,
 open_price numeric NOT NULL, high_price numeric NOT NULL, low_price numeric NOT NULL,
 average_price numeric NOT NULL, close_price numeric NOT NULL,
 trades integer NOT NULL CHECK(trades>0),
 quantity_traded bigint NOT NULL CHECK(quantity_traded>0),
 financial_volume numeric NOT NULL CHECK(financial_volume>0),
 quote_factor integer NOT NULL CHECK(quote_factor IN(1,1000)),
 distribution_number integer NOT NULL, bdi_code text NOT NULL,
 issuer_short_name text NOT NULL, instrument_spec text NOT NULL,
 PRIMARY KEY(trading_date,ticker,isin),
 CHECK(low_price>0 AND low_price<=LEAST(open_price,average_price,close_price)
 AND high_price>=GREATEST(open_price,average_price,close_price))
);
CREATE TABLE IF NOT EXISTS scope3_market_internal.b3_liquidity_windows (
 as_of date PRIMARY KEY,
 session_dates date[] NOT NULL CHECK(cardinality(session_dates)=21 AND session_dates[21]=as_of),
 registered_at timestamptz NOT NULL DEFAULT now()
);
CREATE OR REPLACE VIEW scope3_market_internal.b3_liquidity_21
WITH(security_invoker=true) AS
SELECT w.as_of,q.ticker,q.isin,count(*) AS observed_sessions,
 CASE WHEN count(*)=21 THEN sum(q.financial_volume)/21 END AS average_daily_volume_brl,
 CASE WHEN count(*)=21 THEN 'COMPLETE' ELSE 'INSUFFICIENT_HISTORY' END AS liquidity_status,
 false AS publication_allowed
FROM scope3_market_internal.b3_liquidity_windows w
JOIN scope3_market_internal.b3_history_quotes q ON q.trading_date=ANY(w.session_dates)
JOIN scope3_market_internal.b3_history_quotes latest ON latest.trading_date=w.as_of
 AND latest.ticker=q.ticker AND latest.isin=q.isin
GROUP BY w.as_of,q.ticker,q.isin;
CREATE OR REPLACE VIEW scope3_market_internal.b3_latest_prices
WITH(security_invoker=true) AS
SELECT DISTINCT ON (ticker,isin) q.*,s.source,s.imported_at,
 (SELECT max(trading_date) FROM scope3_market_internal.b3_history_sessions) AS latest_loaded_session,
 ((CURRENT_TIMESTAMP AT TIME ZONE 'America/Sao_Paulo')::date-q.trading_date) AS calendar_days_since_quote,
 (q.trading_date=(SELECT max(trading_date) FROM scope3_market_internal.b3_history_sessions)) AS matches_latest_loaded_session,
 false AS corporate_actions_adjusted,false AS publication_allowed
FROM scope3_market_internal.b3_history_quotes q
JOIN scope3_market_internal.b3_history_sessions s USING(trading_date)
ORDER BY ticker,isin,trading_date DESC;
ALTER TABLE scope3_market_internal.b3_history_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE scope3_market_internal.b3_history_quotes ENABLE ROW LEVEL SECURITY;
ALTER TABLE scope3_market_internal.b3_liquidity_windows ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON scope3_market_internal.b3_history_sessions,scope3_market_internal.b3_history_quotes,
 scope3_market_internal.b3_liquidity_windows,scope3_market_internal.b3_liquidity_21,
 scope3_market_internal.b3_latest_prices FROM PUBLIC,anon,authenticated,service_role;
