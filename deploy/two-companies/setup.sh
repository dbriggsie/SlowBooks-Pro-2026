#!/bin/bash
# ============================================================================
# One-time setup for the two-company server: writes .env with fresh secrets
# and makes the PostgreSQL certificate. Run it on the server itself.
#
#   ./setup.sh us.books.example.com uae.books.example.com
#
# It never overwrites an existing .env: the secrets in it decrypt the
# companies' stored bank numbers and API keys, and a new set cannot.
# ============================================================================
set -euo pipefail
cd "$(dirname "$0")"

US_DOMAIN="${1:-}"
UAE_DOMAIN="${2:-}"

if [ -e .env ]; then
    echo ".env already exists; leaving it as it is."
    echo "Its secrets decrypt the books' stored data: back it up, never regenerate it."
else
    if [ -z "$US_DOMAIN" ] || [ -z "$UAE_DOMAIN" ]; then
        echo "usage: $0 <us-domain> <uae-domain>" >&2
        echo "  e.g. $0 us.books.example.com uae.books.example.com" >&2
        exit 2
    fi
    command -v openssl >/dev/null || { echo "openssl is needed (sudo apt install openssl)" >&2; exit 1; }

    umask 077
    cat > .env <<EOF
# SlowBooks Pro — two companies on one server. Written by setup.sh on $(date -u +%Y-%m-%d).
#
# KEEP A COPY OF THIS FILE SOMEWHERE SAFE, AWAY FROM THE SERVER.
# A backup restored without these exact secrets cannot read the encrypted
# columns (payroll bank numbers, saved API keys), and there is no recovery.

# The web addresses. Each must point at this server in DNS before the first start.
US_DOMAIN=${US_DOMAIN}
UAE_DOMAIN=${UAE_DOMAIN}

# Empty: real certificates from Let's Encrypt. "tls internal": a trial
# certificate Caddy signs itself (the browser warns), for testing without DNS.
CADDY_TLS=

# PostgreSQL administrator: used by db-init and backup.sh only.
POSTGRES_USER=postgres
POSTGRES_PASSWORD=$(openssl rand -hex 24)

# --- US LLC ---
US_DB_NAME=slowbooks_us
US_DB_USER=slowbooks_us
US_DB_PASSWORD=$(openssl rand -hex 24)
US_PAYROLL_ENCRYPTION_SECRET=$(openssl rand -base64 32)
US_SESSION_SECRET_KEY=$(openssl rand -hex 32)
# US payroll forms, if you run payroll:
US_EMPLOYER_EIN=
US_EMPLOYER_STATE=WA
US_SUTA_RATE=0.012

# --- UAE company ---
UAE_DB_NAME=slowbooks_uae
UAE_DB_USER=slowbooks_uae
UAE_DB_PASSWORD=$(openssl rand -hex 24)
UAE_PAYROLL_ENCRYPTION_SECRET=$(openssl rand -base64 32)
UAE_SESSION_SECRET_KEY=$(openssl rand -hex 32)

# The private Docker network (change only if 172.31.250.0/24 is in use).
BOOKS_SUBNET_PREFIX=172.31.250
EOF
    chmod 600 .env
    echo "Wrote .env (readable by you only). Copy it somewhere safe now."
fi

if [ -e certs/postgres/server.crt ] && [ -e certs/postgres/server.key ]; then
    echo "certs/postgres already has a certificate; keeping it."
else
    command -v openssl >/dev/null || { echo "openssl is needed (sudo apt install openssl)" >&2; exit 1; }
    mkdir -p certs/postgres
    # Self-signed is right here: only the app containers on Docker's private
    # network ever connect to the database.
    openssl req -x509 -nodes -newkey rsa:2048 -days 3650 -subj "/CN=postgres" \
        -keyout certs/postgres/server.key -out certs/postgres/server.crt 2>/dev/null
    # The key stays readable by you only; the postgres container starts as
    # root, copies it, and gives the copy to its own postgres user.
    chmod 600 certs/postgres/server.key
    echo "Made the database certificate in certs/postgres/."
fi

echo
echo "Next:  docker compose up -d --build"
echo "Then open both addresses at once and set each company's administrator password."
