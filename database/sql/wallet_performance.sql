CREATE TABLE IF NOT EXISTS scope3_market_internal.wallet_position_events (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, wallet_id integer NOT NULL REFERENCES public.wallets(id) ON DELETE CASCADE,
 ticker text NOT NULL, effective_date date NOT NULL, quantity numeric NOT NULL CHECK(quantity>=0),
 event_type text NOT NULL CHECK(event_type IN ('BASELINE','BUY','EDIT','REMOVE')), recorded_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS wallet_position_events_lookup ON scope3_market_internal.wallet_position_events(wallet_id,effective_date,id);
ALTER TABLE scope3_market_internal.wallet_position_events ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON scope3_market_internal.wallet_position_events FROM PUBLIC,anon,authenticated,service_role;
CREATE TABLE IF NOT EXISTS scope3_market_internal.wallet_price_history (
 ticker text NOT NULL, trading_date date NOT NULL, close numeric NOT NULL CHECK(close>0), source_digest text NOT NULL,
 PRIMARY KEY(ticker,trading_date)
);
ALTER TABLE scope3_market_internal.wallet_price_history ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON scope3_market_internal.wallet_price_history FROM PUBLIC,anon,authenticated,service_role;
INSERT INTO scope3_market_internal.wallet_position_events(wallet_id,ticker,effective_date,quantity,event_type)
SELECT a.wallet_id,a.ticker,(now() AT TIME ZONE 'America/Sao_Paulo')::date,a.quantity,'BASELINE'
FROM public.assets a WHERE a.quantity>0 AND NOT EXISTS(SELECT 1 FROM scope3_market_internal.wallet_position_events e WHERE e.wallet_id=a.wallet_id AND e.ticker=a.ticker);
INSERT INTO scope3_market_internal.wallet_price_history(ticker,trading_date,close,source_digest)
SELECT ticker,trade_date,close,source_digest FROM scope3_market_internal.bolsai_quote_cache
ON CONFLICT DO NOTHING;
INSERT INTO public.wallets(user_id,name) SELECT id,'Principal' FROM public.users ON CONFLICT(user_id,name) DO NOTHING;