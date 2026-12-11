#!/bin/sh
set -eu
psql --set=ON_ERROR_STOP=1 --username postgres --dbname ukrytie <<'SQL'
\getenv app_pass APP_BOOTSTRAP_PASSWORD
\getenv lookup_pass MX_BOOTSTRAP_PASSWORD
CREATE ROLE ukrytie LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'app_pass';
CREATE ROLE mail_lookup LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'lookup_pass';
REVOKE ALL ON DATABASE ukrytie FROM PUBLIC;
GRANT CONNECT ON DATABASE ukrytie TO ukrytie, mail_lookup;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE, CREATE ON SCHEMA public TO ukrytie;
GRANT USAGE ON SCHEMA public TO mail_lookup;
SQL

