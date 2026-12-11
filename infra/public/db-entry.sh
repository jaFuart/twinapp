#!/bin/sh
set -eu
export POSTGRES_PASSWORD="$(tr -d '\r\n' </run/secrets/db_admin)"
export APP_BOOTSTRAP_PASSWORD="$(tr -d '\r\n' </run/secrets/db_application)"
export MX_BOOTSTRAP_PASSWORD="$(tr -d '\r\n' </run/secrets/db_lookup)"
exec /usr/local/bin/docker-entrypoint.sh postgres

