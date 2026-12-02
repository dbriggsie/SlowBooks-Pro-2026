#!/bin/bash
# ============================================================================
# Update SlowBooks Pro on this server: back up, take the new code, install
# its Python packages, restart both companies (each brings its database up
# to date as it starts).
#
#   sudo /opt/slowbooks/app/deploy/ubuntu/update.sh
# ============================================================================
set -euo pipefail
APP=/opt/slowbooks/app
VENV=/opt/slowbooks/venv
[ "$(id -u)" -eq 0 ] || { echo "run it with sudo" >&2; exit 1; }

echo "== Backing up first"
/usr/local/sbin/slowbooks-backup

echo "== New code"
git -C "$APP" pull --ff-only
chown -R root:root "$APP"
chmod -R go-w "$APP"

echo "== Python packages"
"$VENV/bin/pip" install -q -r "$APP/requirements.txt"

echo "== Restarting"
install -m 644 "$APP/deploy/ubuntu/slowbooks@.service" /etc/systemd/system/slowbooks@.service
install -m 755 "$APP/deploy/ubuntu/backup.sh" /usr/local/sbin/slowbooks-backup
systemctl daemon-reload
for env in /etc/slowbooks/*.env; do
    key=$(basename "$env" .env)
    systemctl restart "slowbooks@$key"
    echo "slowbooks@$key restarted."
done
echo "Done. journalctl -u 'slowbooks@*' -f shows the logs."
