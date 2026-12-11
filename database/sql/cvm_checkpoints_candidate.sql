-- Candidate only. Run after CVM staging and group roles.
CREATE TABLE IF NOT EXISTS scope3_market_internal.cvm_checkpoints (
 collector text NOT NULL CHECK(collector IN ('fii','stock','yield')),
 event text NOT NULL CHECK(event IN ('attempt','success')),
 day date NOT NULL,
 PRIMARY KEY(collector,event,day)
);
ALTER TABLE scope3_market_internal.cvm_checkpoints ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON scope3_market_internal.cvm_checkpoints FROM PUBLIC,anon,authenticated,service_role,scope3_cvm_reader,scope3_cvm_writer;
GRANT SELECT,INSERT ON scope3_market_internal.cvm_checkpoints TO scope3_cvm_writer;
DROP POLICY IF EXISTS cvm_checkpoint_select ON scope3_market_internal.cvm_checkpoints;
DROP POLICY IF EXISTS cvm_checkpoint_insert ON scope3_market_internal.cvm_checkpoints;
CREATE POLICY cvm_checkpoint_select ON scope3_market_internal.cvm_checkpoints FOR SELECT TO scope3_cvm_writer USING(true);
CREATE POLICY cvm_checkpoint_insert ON scope3_market_internal.cvm_checkpoints FOR INSERT TO scope3_cvm_writer WITH CHECK(day <= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date);
