# Two companies on one Ubuntu server, no Docker

A US company and a UAE company, each at its own HTTPS address, installed
straight onto Ubuntu: PostgreSQL, the app run by systemd, Caddy for the
certificates. No containers anywhere.

```
                        ┌──────────────── one Ubuntu server ────────────────┐
 https://us.books…   ──►│ caddy ──► slowbooks@us  (127.0.0.1:3001) ──► slowbooks_us   │
 https://uae.books…  ──►│       └─► slowbooks@uae (127.0.0.1:3002) ──► slowbooks_uae  │
                        │                               (PostgreSQL)        │
                        └───────────────────────────────────────────────────┘
```

The two companies share the program and the PostgreSQL server, and nothing
else: each has its own database and database login (refused by the other's
database), its own encryption and session secrets, users and roles, audit
log, backups and invoice templates. Signing in to one is not signing in to
the other.

(The Docker kit in [../two-companies/](../two-companies/README.md) does the
same with containers. Use one or the other.)

## 1. The server

- **Ubuntu 24.04 LTS** (22.04 works too): 2 vCPU, **4 GB RAM**, 40 GB disk.
- Lock it down first: updates, a firewall, SSH by key only
  ([docs/cloud-hosting.md](../../docs/cloud-hosting.md), step 2). The firewall
  needs SSH, 80 and 443 open:

  ```bash
  sudo ufw allow OpenSSH && sudo ufw allow 80/tcp && sudo ufw allow 443/tcp
  sudo ufw enable
  ```

- **DNS:** two `A` records pointing at the server, e.g. `us.books.example.com`
  and `uae.books.example.com`, before you install: Caddy asks Let's Encrypt
  for each certificate as it starts.

## 2. Install

```bash
sudo apt install -y git
sudo git clone https://github.com/dbriggsie/SlowBooks-Pro-2026.git /opt/slowbooks/app
cd /opt/slowbooks/app
sudo git checkout main
sudo deploy/ubuntu/install.sh us.books.example.com uae.books.example.com
```

It takes about five minutes. It installs the system packages, PostgreSQL,
Caddy and the app's Python packages; makes each company's database, login and
settings; starts both companies and Caddy; and checks that both answer.

**Then open both addresses at once** and set each company's administrator
password: until it is set, whoever reaches the address first could set it.

The UAE company starts as a UAE company (AED, the UAE chart of accounts, 5%
VAT, A4 paper); the US company as the app always has. That is decided once,
when each database is first set up (`SLOWBOOKS_COUNTRY` in its settings file).

> **Copy `/etc/slowbooks/us.env` and `/etc/slowbooks/uae.env` somewhere safe,
> away from the server, now.** They hold each company's secrets: a backup
> restored without them cannot read its encrypted columns (payroll bank
> numbers, saved API keys), and there is no recovery.

### A private repository

If the code lives in a private GitHub repository, the server needs read
access to it. The simplest is a read-only **deploy key**:

```bash
sudo ssh-keygen -t ed25519 -N "" -f /root/.ssh/slowbooks_deploy
sudo cat /root/.ssh/slowbooks_deploy.pub
```

Add that public key on GitHub (the repository → Settings → Deploy keys,
read-only), then clone with the SSH address:

```bash
sudo GIT_SSH_COMMAND="ssh -i /root/.ssh/slowbooks_deploy" \
  git clone git@github.com:<you>/<repository>.git /opt/slowbooks/app
sudo git -C /opt/slowbooks/app config core.sshCommand "ssh -i /root/.ssh/slowbooks_deploy"
```

## 3. Day to day

| To | Run |
|---|---|
| See if both are running | `systemctl status 'slowbooks@*'` |
| Read one company's log | `journalctl -u slowbooks@uae -f` |
| Restart one company | `sudo systemctl restart slowbooks@us` |
| Stop / start both | `sudo systemctl stop 'slowbooks@*'` / `sudo systemctl start slowbooks@us slowbooks@uae` |
| Change a company's settings | edit `/etc/slowbooks/uae.env`, then restart it |

Both start by themselves when the server boots.

## 4. Updating

```bash
sudo /opt/slowbooks/app/deploy/ubuntu/update.sh
```

It backs up both companies, pulls the new code (`git pull`), installs any new
Python packages and restarts both; each brings its database up to date as it
starts.

## 5. Backups

Every night at about 02:15 both databases are dumped into
`/var/backups/slowbooks/us/` and `/var/backups/slowbooks/uae/` (the newest 30
of each are kept). Run one now with `sudo slowbooks-backup`. Each company can
also make a backup from the browser (Settings → Backups → Backup / Restore),
kept in `/var/lib/slowbooks/<company>/backups`.

**A backup on the same disk is not a backup.** Copy them off the server
nightly, with the settings files, e.g. with [rclone](https://rclone.org) to
any cloud bucket (`sudo crontab -e`):

```cron
45 2 * * * rclone copy /var/backups/slowbooks remote:slowbooks-backups && rclone copy /etc/slowbooks remote:slowbooks-settings
```

and turn on your provider's weekly disk snapshots as a second layer.

**Restore one company** (the other is not touched):

```bash
sudo systemctl stop slowbooks@uae
sudo cat /var/backups/slowbooks/uae/uae_YYYYMMDD_HHMMSS.dump |
  sudo -u postgres pg_restore --clean --if-exists --single-transaction -d slowbooks_uae
sudo systemctl start slowbooks@uae
```

(The backups folder is root's alone, so the file is handed to `pg_restore`
through the pipe.) Try a restore once, on a spare server, before you need one.

## 6. Your own invoice design

Each company has its own templates folder:
`/var/lib/slowbooks/us/templates` and `/var/lib/slowbooks/uae/templates`.
Copy a built-in template there and change it (colours, fonts, layout, Arabic
headings), e.g. for the UAE company's invoices:

```bash
sudo cp /opt/slowbooks/app/app/templates/invoice_pdf.html /var/lib/slowbooks/uae/templates/
sudo chown slowbooks:slowbooks /var/lib/slowbooks/uae/templates/invoice_pdf.html
sudo nano /var/lib/slowbooks/uae/templates/invoice_pdf.html
```

The next invoice printed uses it; the US company's are unchanged.
[docs/local-templates.md](../../docs/local-templates.md) says what each
template receives. Print a test invoice after every update.

## Where everything is

| What | Where |
|---|---|
| The program | `/opt/slowbooks/app` (owned by root, read-only to the service) |
| Its Python | `/opt/slowbooks/venv` |
| Each company's settings and secrets | `/etc/slowbooks/us.env`, `/etc/slowbooks/uae.env` |
| Each company's files (in-app backups, templates) | `/var/lib/slowbooks/us`, `/var/lib/slowbooks/uae` |
| Nightly backups | `/var/backups/slowbooks/` |
| The services | `slowbooks@us`, `slowbooks@uae` (`/etc/systemd/system/slowbooks@.service`) |
| The web front | `/etc/caddy/Caddyfile` |

## Trying it without DNS

On a test VM, give the companies names that resolve locally and let Caddy
sign its own certificate (the browser warns once):

```bash
echo "127.0.0.1 us.books.test uae.books.test" | sudo tee -a /etc/hosts
sudo SLOWBOOKS_TLS=internal deploy/ubuntu/install.sh us.books.test uae.books.test
```

## Before you rely on it

- **Where the books are kept.** UAE VAT records are kept 5 years and
  Corporate Tax records 7; ask your UAE tax agent whether a server outside the
  UAE is acceptable, and choose its region accordingly.
- **Two-factor sign-in.** SlowBooks has none. To keep the sign-in page off the
  open internet, put the server behind a VPN such as Tailscale and open 443
  only to it ([docs/cloud-hosting.md](../../docs/cloud-hosting.md)).
