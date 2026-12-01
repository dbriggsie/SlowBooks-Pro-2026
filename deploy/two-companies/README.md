# Two companies on one Linux server (Docker)

A US company and a UAE company, each with its own HTTPS address, on one
cloud server: one PostgreSQL, one SlowBooks container per company, and Caddy
in front for the certificates.

```
                       ┌──────────── one server ─────────────┐
 https://us.books…  ──►│ caddy ──► slowbooks-us  ──► slowbooks_us   │
 https://uae.books… ──►│       └─► slowbooks-uae ──► slowbooks_uae  │
                       │                     (one postgres)  │
                       └─────────────────────────────────────┘
```

**What the two companies share:** the server, and the PostgreSQL server
process. **What they do not:** everything else. Each has its own database
and its own database login, which is refused by the other company's database.
Each also has its own encryption and session secrets, users and roles, audit
log, uploads and backups. Signing in to one is not signing in to the other:
the people who use both get a sign-in in each.

[docs/cloud-hosting.md](../../docs/cloud-hosting.md) is the long version for
one company. It explains the server hardening (SSH, firewall, fail2ban) that
this guide skips, and all of it applies here too.

## 1. The server

- Ubuntu 24.04 LTS (or any Linux with Docker), 2 vCPU, **4 GB RAM**, 40 GB
  disk is comfortable for two small companies.
- Lock it down first (docs/cloud-hosting.md, step 2), then:

```bash
sudo apt install -y docker.io docker-compose-v2 git openssl
sudo usermod -aG docker "$USER"     # log out and back in afterwards
sudo ufw allow 80/tcp && sudo ufw allow 443/tcp
```

- **DNS:** two `A` records pointing at the server's public address, for
  example `us.books.example.com` and `uae.books.example.com`. Set them
  before the first start: Caddy asks Let's Encrypt for each certificate as
  it starts, and that only works once the names resolve to this server.

## 2. Setup (once)

```bash
git clone <your fork's URL> ~/slowbooks
cd ~/slowbooks/deploy/two-companies
./setup.sh us.books.example.com uae.books.example.com
```

`setup.sh` writes `.env` with freshly generated secrets: a database password
per company, a payroll/API-key encryption secret per company, and a session
key per company. It also makes the database's TLS certificate. It never
overwrites an existing `.env`.

> **Copy `.env` somewhere safe, away from the server, now.** A backup
> restored without the same secrets cannot read the encrypted columns
> (payroll bank numbers, saved API keys). There is no recovery.

## 3. Start

```bash
docker compose up -d --build
docker compose ps
```

All five services should be **Up** and **db-init** should be **Exited (0)**:
it creates the databases and logins, then stops. The first build takes a few
minutes.

**Then immediately open both addresses** and set each company's
administrator password. Until a company's password is set, whoever reaches
its address first could set it.

The UAE company starts as a UAE company: AED as the home currency, the UAE
chart of accounts (Output and Input VAT, Corporate Tax, end-of-service
provision), VAT at 5% and A4 paper. Its TRN and emirate are checked as you
enter them, and once the TRN is set, its invoices print as **TAX INVOICE**
with both parties' TRNs. The US company starts as the app always has. Which
country a database gets is decided once, when it is first seeded
(`SLOWBOOKS_COUNTRY` in `compose.yml`), and cannot be changed afterwards.
[docs/design/uae.md](../../docs/design/uae.md) lists what is built and what
comes next (the VAT engine, the VAT 201 return, Corporate Tax).

## 4. Backups that leave the machine

`backup.sh` dumps both companies into `./backups`, one file per company, and
keeps the newest 30 of each:

```bash
./backup.sh
```

Nightly, from `crontab -e`:

```cron
0 2 * * *  $HOME/slowbooks/deploy/two-companies/backup.sh >> $HOME/backup.log 2>&1
30 2 * * * rclone copy $HOME/slowbooks/deploy/two-companies/backups remote:slowbooks-backups
```

A dump on the same disk is not a backup: copy it off the machine (rclone to
any cloud bucket, or `scp` to a machine you own), and turn on your provider's
weekly disk snapshots as a second layer. Each company can also make backups
from the browser, under **Settings → Backups → Backup / Restore**.

**Restore one company** from a dump (the other company is not touched):

```bash
docker compose stop slowbooks-uae
docker compose exec -T postgres pg_restore -U postgres --clean --if-exists \
  --single-transaction -d slowbooks_uae < backups/uae_slowbooks_uae_YYYYMMDD_HHMMSS.dump
docker compose start slowbooks-uae
```

Try a restore once, on a spare server, before you need one.

## 5. Updating

```bash
cd ~/slowbooks && git pull
cd deploy/two-companies
./backup.sh
SLOWBOOKS_COMMIT=$(git rev-parse HEAD) docker compose up -d --build
```

Each company's database is migrated as its container starts.

## Day to day

| To | Run (in this folder) |
|---|---|
| See what is running | `docker compose ps` |
| Read one company's log | `docker compose logs -f slowbooks-uae` |
| Restart one company | `docker compose restart slowbooks-us` |
| Stop everything (data stays) | `docker compose down` |
| Start again | `docker compose up -d` |

Never run `docker compose down -v`: `-v` deletes the volumes, which hold the
databases.

## Trying it without DNS

On a test machine, give the companies names that resolve locally and let
Caddy sign its own certificate:

```bash
./setup.sh us.books.test uae.books.test
sed -i 's/^CADDY_TLS=$/CADDY_TLS="tls internal"/' .env
echo "127.0.0.1 us.books.test uae.books.test" | sudo tee -a /etc/hosts
docker compose up -d --build
```

The browser warns once about the certificate; that is expected here, never
in production.

## A third company

Add it in three places, following the pattern of the other two:

1. `compose.yml`: add a `slowbooks-<key>` service with its own volumes, and
   add the key to db-init's `COMPANIES` and its three `<KEY>_DB_*` variables.
2. `.env`: the new `<KEY>_` secrets (`openssl rand -hex 24`,
   `openssl rand -base64 32`, `openssl rand -hex 32`) and `<KEY>_DOMAIN`.
3. `Caddyfile`: a site block for the new address. Also add the key to the
   loop in `backup.sh`.

## Before you rely on it

- **Where the books are kept.** UAE law requires VAT records to be kept for 5
  years and Corporate Tax records for 7, and produced to the FTA on request.
  Ask your UAE tax agent whether keeping them on a server outside the UAE is
  acceptable, and choose the server's region accordingly.
- **Two-factor sign-in.** SlowBooks has none. If that matters to you, put
  both addresses behind a VPN such as Tailscale, or behind an identity-aware
  proxy, and open 443 only to that (docs/cloud-hosting.md, "What it does not
  give you").
- **Intercompany.** If one owner holds both companies, their transactions
  with each other are related-party transactions for UAE Corporate Tax.
  Record each side in each company's own books; there is no consolidation
  between the two.
