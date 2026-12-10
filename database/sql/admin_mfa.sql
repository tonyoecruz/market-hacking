-- Admin authentication state: no plaintext credentials or session tokens.
CREATE TABLE IF NOT EXISTS scope3_market_internal.admin_auth_state (
 singleton boolean PRIMARY KEY DEFAULT true CHECK(singleton),
 attempts timestamptz[] NOT NULL DEFAULT '{}' CHECK(cardinality(attempts)<=5),
 seed_fingerprint text,
 last_totp_step bigint,
 session_digest text,
 credential_version text,
 created_at timestamptz,
 last_activity timestamptz,
 CHECK(session_digest IS NULL OR (credential_version IS NOT NULL AND created_at IS NOT NULL AND last_activity IS NOT NULL))
);
INSERT INTO scope3_market_internal.admin_auth_state(singleton) VALUES(true) ON CONFLICT DO NOTHING;
ALTER TABLE scope3_market_internal.admin_auth_state ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON scope3_market_internal.admin_auth_state FROM PUBLIC,anon,authenticated,service_role;
