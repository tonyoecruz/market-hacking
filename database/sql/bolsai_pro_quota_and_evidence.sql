ALTER TABLE scope3_market_internal.bolsai_cycles DROP CONSTRAINT bolsai_cycles_reserved_check, DROP CONSTRAINT bolsai_cycles_attempted_check, DROP CONSTRAINT bolsai_cycles_updated_check;
ALTER TABLE scope3_market_internal.bolsai_cycles ADD CONSTRAINT bolsai_cycles_reserved_check CHECK(reserved BETWEEN 0 AND 10000), ADD CONSTRAINT bolsai_cycles_attempted_check CHECK(attempted BETWEEN 0 AND 10000), ADD CONSTRAINT bolsai_cycles_updated_check CHECK(updated BETWEEN 0 AND 10000);
CREATE TABLE IF NOT EXISTS scope3_market_internal.bolsai_pro_evidence (
 dataset text NOT NULL, ticker text NOT NULL, fetched_at timestamptz NOT NULL DEFAULT now(), source_digest text NOT NULL, payload jsonb NOT NULL, PRIMARY KEY(dataset,ticker)
);
ALTER TABLE scope3_market_internal.bolsai_pro_evidence ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON scope3_market_internal.bolsai_pro_evidence FROM PUBLIC,anon,authenticated,service_role;