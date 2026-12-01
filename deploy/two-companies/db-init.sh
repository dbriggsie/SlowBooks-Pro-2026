#!/bin/sh
# ============================================================================
# One database login and one database per company. Runs in the db-init
# container at every `docker compose up`, then exits; safe to run any number
# of times.
#
#   COMPANIES             space-separated keys, e.g. "us uae"
#   <KEY>_DB_NAME         the company's database   (US_DB_NAME, UAE_DB_NAME)
#   <KEY>_DB_USER         its own login, which owns that database
#   <KEY>_DB_PASSWORD     that login's password, kept in step with .env
#
# Each company's login can connect to its own database only: CONNECT is
# taken away from PUBLIC on every company database, so the US app's login
# cannot open the UAE books and the other way round.
# ============================================================================
set -eu

for key in $COMPANIES; do
    KEY=$(echo "$key" | tr '[:lower:]' '[:upper:]')
    eval "db=\${${KEY}_DB_NAME:?${KEY}_DB_NAME is not set}"
    eval "user=\${${KEY}_DB_USER:?${KEY}_DB_USER is not set}"
    eval "password=\${${KEY}_DB_PASSWORD:?${KEY}_DB_PASSWORD is not set}"

    echo "db-init: company '$key' -> database $db, login $user"

    # psql quotes :'v' as a literal and format(%I/%L) quotes identifiers and
    # literals, so nothing in a name or password is read as SQL.
    psql -v ON_ERROR_STOP=1 -q -v db="$db" -v usr="$user" -v pw="$password" <<'SQL'
SELECT format('CREATE ROLE %I LOGIN', :'usr')
 WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'usr') \gexec
SELECT format('ALTER ROLE %I WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD %L', :'usr', :'pw') \gexec
SELECT format('CREATE DATABASE %I OWNER %I', :'db', :'usr')
 WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = :'db') \gexec
SELECT format('ALTER DATABASE %I OWNER TO %I', :'db', :'usr') \gexec
SELECT format('REVOKE ALL ON DATABASE %I FROM PUBLIC', :'db') \gexec
SELECT format('GRANT ALL ON DATABASE %I TO %I', :'db', :'usr') \gexec
SQL
done

echo "db-init: done"
