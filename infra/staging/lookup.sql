\set ON_ERROR_STOP on
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'stage_mail_lookup') THEN
        CREATE ROLE stage_mail_lookup LOGIN PASSWORD 'local-lookup-only';
    END IF;
END
$$;
GRANT CONNECT ON DATABASE ukrytie TO stage_mail_lookup;
GRANT USAGE ON SCHEMA public TO stage_mail_lookup;
GRANT SELECT (address, state, user_id) ON identities TO stage_mail_lookup;
GRANT SELECT (id, status, verified_at) ON users TO stage_mail_lookup;
