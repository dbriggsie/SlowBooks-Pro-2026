#!/bin/bash
# ============================================================================
# SlowBooks Pro on Ubuntu, no Docker: a US and a UAE company on one server.
#
#   sudo git clone <your repository URL> /opt/slowbooks/app
#   cd /opt/slowbooks/app
#   sudo deploy/ubuntu/install.sh us.books.example.com uae.books.example.com
#
# What it sets up (Ubuntu 24.04 LTS; 22.04 works too):
#
#   PostgreSQL     Ubuntu's own; a database and a login per company, TLS on
#                  (Ubuntu's default), each login refused by the other's database
#   the app        one copy in /opt/slowbooks/app, its Python in
#                  /opt/slowbooks/venv, run by systemd as two services:
#                    slowbooks@us   127.0.0.1:3001   the US company
#                    slowbooks@uae  127.0.0.1:3002   the UAE company
#   settings       /etc/slowbooks/us.env and uae.env: each company's database
#                  login, encryption and session secrets, web address
#   data           /var/lib/slowbooks/<company>: in-app backups and the
#                  company's own invoice templates (templates/)
#   Caddy          HTTPS for both addresses, certificates from Let's Encrypt
#   backups        every night at 02:15, both databases dumped into
#                  /var/backups/slowbooks/<company>, the newest 30 kept
#
# Safe to run again (after an update, or to repair): it never replaces a
# settings file, a secret or a database, and never deletes anything.
#
# Options (environment):
#   SLOWBOOKS_TLS=internal   Caddy signs its own certificate (a trial with no
#                            DNS); the browser warns. Leave unset for real ones.
#   SLOWBOOKS_NO_OCR=1       skip tesseract and poppler (receipt scanning)
# ============================================================================
set -euo pipefail

US_DOMAIN="${1:-}"
UAE_DOMAIN="${2:-}"

APP=/opt/slowbooks/app
VENV=/opt/slowbooks/venv
ETC=/etc/slowbooks
DATA=/var/lib/slowbooks
BACKUPS=/var/backups/slowbooks
COMPANIES="us uae"
SRC="$(cd "$(dirname "$0")/../.." && pwd)"

say() { printf '\n== %s\n' "$*"; }
die() { printf 'install.sh: %s\n' "$*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || die "run it with sudo"
[ -r /etc/os-release ] && . /etc/os-release
[ "${ID:-}" = "ubuntu" ] || [ "${ID_LIKE:-}" = "debian" ] || [ "${ID:-}" = "debian" ] ||
    die "this script is for Ubuntu (or Debian); found ${PRETTY_NAME:-an unknown system}"
if [ ! -e "$ETC/us.env" ] || [ ! -e "$ETC/uae.env" ]; then
    [ -n "$US_DOMAIN" ] && [ -n "$UAE_DOMAIN" ] ||
        die "usage: sudo $0 <us-domain> <uae-domain>   (e.g. us.books.example.com uae.books.example.com)"
fi

# --- 1. system packages ------------------------------------------------------
say "System packages"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q --no-install-recommends \
    python3 python3-venv python3-pip git openssl curl ca-certificates gnupg \
    postgresql postgresql-client \
    libcairo2 libpango-1.0-0 libpangocairo-1.0-0 libgdk-pixbuf-2.0-0 libffi8 \
    libjpeg-turbo8 libxml2 libxslt1.1 shared-mime-info fonts-dejavu-core
if [ -z "${SLOWBOOKS_NO_OCR:-}" ]; then
    apt-get install -y -q --no-install-recommends tesseract-ocr poppler-utils
fi

# Caddy from its own repository (Ubuntu's package is older); if that
# repository cannot be reached, Ubuntu's own package does the same job.
if ! command -v caddy >/dev/null; then
    say "Caddy"
    if curl -1sLf https://dl.cloudsmith.io/public/caddy/stable/gpg.key |
        gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg 2>/dev/null &&
        curl -1sLf https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt \
            -o /etc/apt/sources.list.d/caddy-stable.list &&
        apt-get update -q && apt-get install -y -q caddy; then
        echo "Caddy installed from its own repository."
    else
        rm -f /etc/apt/sources.list.d/caddy-stable.list
        apt-get update -q
        apt-get install -y -q caddy
        echo "Caddy installed from Ubuntu's repository."
    fi
fi

# --- 2. the program ----------------------------------------------------------
say "SlowBooks Pro in $APP"
id slowbooks >/dev/null 2>&1 ||
    useradd --system --home-dir /opt/slowbooks --shell /usr/sbin/nologin slowbooks
mkdir -p /opt/slowbooks
if [ "$SRC" != "$APP" ]; then
    # run from another checkout: copy it in, secrets and dumps left behind
    mkdir -p "$APP"
    tar -C "$SRC" --exclude=./deploy/two-companies/.env --exclude=./deploy/two-companies/certs \
        --exclude=./deploy/two-companies/backups --exclude=./.venv --exclude='__pycache__' \
        --exclude=./.env -cf - . | tar -C "$APP" -xf -
fi
# the program is root's and read-only to the service: it writes only to its
# data folder
chown -R root:root "$APP"
chmod -R go-w "$APP"
if [ ! -x "$VENV/bin/python" ]; then
    python3 -m venv "$VENV"
fi
"$VENV/bin/pip" install -q --upgrade pip
"$VENV/bin/pip" install -q -r "$APP/requirements.txt"

# --- 3. each company's settings and secrets ----------------------------------
say "Settings in $ETC"
mkdir -p "$ETC"
chown root:slowbooks "$ETC"
chmod 750 "$ETC"
write_env() {
    local key="$1" domain="$2" port="$3" country="$4"
    local file="$ETC/$key.env"
    if [ -e "$file" ]; then
        echo "$file exists; kept as it is."
        return
    fi
    # readable by root and the service only (a subshell, so the tighter
    # umask does not reach the folders made after it)
    ( umask 027
    cat >"$file" <<EOF
# SlowBooks Pro: the ${key^^} company. Written by install.sh on $(date -u +%Y-%m-%d).
# KEEP A COPY OF THIS FILE SOMEWHERE SAFE, AWAY FROM THE SERVER: a backup
# restored without these exact secrets cannot read its encrypted columns.
DATABASE_URL=postgresql://slowbooks_${key}:$(openssl rand -hex 24)@127.0.0.1:5432/slowbooks_${key}?sslmode=require
PAYROLL_ENCRYPTION_SECRET=$(openssl rand -base64 32)
SESSION_SECRET_KEY=$(openssl rand -hex 32)
CORS_ALLOW_ORIGINS=https://${domain}
# a fresh database is seeded for this country (US, or AE for the UAE); read once
SLOWBOOKS_COUNTRY=${country}

APP_DEBUG=false
FORCE_HTTPS=true
APP_HOST=127.0.0.1
APP_PORT=${port}
APP_WORKERS=1
FORWARDED_ALLOW_IPS=127.0.0.1
RATE_LIMIT_ENABLED=1
SESSION_IDLE_TIMEOUT_SECONDS=14400
SLOWBOOKS_ENV_FILE=${file}
SLOWBOOKS_DATA_DIR=${DATA}/${key}
# your own invoice and statement layouts: docs/local-templates.md
SLOWBOOKS_LOCAL_TEMPLATES_DIR=${DATA}/${key}/templates
EOF
    if [ "$country" = "US" ]; then
        printf '\n# US payroll forms, if you run payroll\nEMPLOYER_EIN=\nEMPLOYER_STATE=WA\nSUTA_RATE=0.012\n' >>"$file"
    fi
    )
    chown root:slowbooks "$file"
    chmod 640 "$file"
    echo "Wrote $file."
}
write_env us "$US_DOMAIN" 3001 US
write_env uae "$UAE_DOMAIN" 3002 AE

env_value() { grep -E "^$2=" "$ETC/$1.env" | head -1 | cut -d= -f2-; }

mkdir -p "$DATA"
chown root:slowbooks "$DATA"
chmod 750 "$DATA"
for key in $COMPANIES; do
    mkdir -p "$DATA/$key/templates" "$DATA/$key/backups" "$BACKUPS/$key"
    chown -R slowbooks:slowbooks "$DATA/$key"
    chmod 750 "$DATA/$key"
done
chmod 700 "$BACKUPS"

# --- 4. PostgreSQL: a login and a database per company -----------------------
say "PostgreSQL"
systemctl enable --now postgresql >/dev/null 2>&1 || service postgresql start
for _ in $(seq 1 30); do
    sudo -u postgres psql -tAc "select 1" >/dev/null 2>&1 && break
    sleep 1
done
if [ "$(sudo -u postgres psql -tAc 'show ssl')" != "on" ]; then
    # Ubuntu ships it on, with a self-signed certificate; turn it back on
    sudo -u postgres psql -qc "ALTER SYSTEM SET ssl = on"
    systemctl restart postgresql
fi
for key in $COMPANIES; do
    url="$(env_value "$key" DATABASE_URL)"
    user="slowbooks_${key}"
    db="slowbooks_${key}"
    password="$(printf '%s' "$url" | sed -E 's#^postgresql://[^:]+:([^@]+)@.*#\1#')"
    sudo -u postgres psql -v ON_ERROR_STOP=1 -q -v db="$db" -v usr="$user" -v pw="$password" <<'SQL'
SELECT format('CREATE ROLE %I LOGIN', :'usr')
 WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'usr') \gexec
SELECT format('ALTER ROLE %I WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD %L', :'usr', :'pw') \gexec
SELECT format('CREATE DATABASE %I OWNER %I', :'db', :'usr')
 WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = :'db') \gexec
SELECT format('ALTER DATABASE %I OWNER TO %I', :'db', :'usr') \gexec
SELECT format('REVOKE ALL ON DATABASE %I FROM PUBLIC', :'db') \gexec
SELECT format('GRANT ALL ON DATABASE %I TO %I', :'db', :'usr') \gexec
SQL
    echo "Database $db, login $user."
done

# --- 5. the services ---------------------------------------------------------
say "Services"
install -m 644 "$APP/deploy/ubuntu/slowbooks@.service" /etc/systemd/system/slowbooks@.service
install -m 644 "$APP/deploy/ubuntu/slowbooks-backup.service" /etc/systemd/system/slowbooks-backup.service
install -m 644 "$APP/deploy/ubuntu/slowbooks-backup.timer" /etc/systemd/system/slowbooks-backup.timer
install -m 755 "$APP/deploy/ubuntu/backup.sh" /usr/local/sbin/slowbooks-backup
systemctl daemon-reload
for key in $COMPANIES; do
    systemctl enable slowbooks@"$key" >/dev/null 2>&1
    systemctl restart slowbooks@"$key"
done
systemctl enable --now slowbooks-backup.timer >/dev/null 2>&1

# --- 6. Caddy ----------------------------------------------------------------
say "Caddy"
us_domain="$(env_value us CORS_ALLOW_ORIGINS | sed 's#^https://##')"
uae_domain="$(env_value uae CORS_ALLOW_ORIGINS | sed 's#^https://##')"
tls_line=""
[ "${SLOWBOOKS_TLS:-}" = "internal" ] && tls_line="tls internal"
if [ -e /etc/caddy/Caddyfile ] && ! grep -q "SlowBooks Pro" /etc/caddy/Caddyfile; then
    cp /etc/caddy/Caddyfile "/etc/caddy/Caddyfile.before-slowbooks"
fi
cat >/etc/caddy/Caddyfile <<EOF
# SlowBooks Pro: one site per company (written by deploy/ubuntu/install.sh).
# Each name must point at this server in DNS, with ports 80 and 443 open.

${us_domain} {
	${tls_line}
	encode gzip
	reverse_proxy 127.0.0.1:3001
}

${uae_domain} {
	${tls_line}
	encode gzip
	reverse_proxy 127.0.0.1:3002
}
EOF
systemctl enable caddy >/dev/null 2>&1
systemctl restart caddy

# --- 7. check ----------------------------------------------------------------
say "Check"
ok=1
for key in $COMPANIES; do
    port="$(env_value "$key" APP_PORT)"
    for _ in $(seq 1 90); do
        curl -fs -o /dev/null "http://127.0.0.1:$port/health" && break
        sleep 2
    done
    if curl -fs -o /dev/null "http://127.0.0.1:$port/health"; then
        echo "slowbooks@$key answers on 127.0.0.1:$port."
    else
        ok=0
        echo "slowbooks@$key does not answer yet: journalctl -u slowbooks@$key -n 50" >&2
    fi
done

cat <<EOF

SlowBooks Pro is installed.

  US company:   https://${us_domain}
  UAE company:  https://${uae_domain}

Open both NOW and set each company's administrator password: until it is set,
whoever reaches the address first could set it.

Keep a copy of ${ETC}/us.env and ${ETC}/uae.env away from this server.
Backups run nightly into ${BACKUPS}; copy them off the server too
(deploy/ubuntu/README.md, "Backups").
EOF
[ "$ok" -eq 1 ]
