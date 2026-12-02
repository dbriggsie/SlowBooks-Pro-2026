#!/bin/bash
# ============================================================================
# Back up every SlowBooks Pro company on this server: one pg_dump (custom
# format, the one Settings -> Backups -> Restore reads) per company, into
# /var/backups/slowbooks/<company>/, keeping the newest KEEP (default 30).
# Installed as /usr/local/sbin/slowbooks-backup; run nightly by
# slowbooks-backup.timer, or by hand: sudo slowbooks-backup
#
# A dump on the same disk is not a backup: copy /var/backups/slowbooks off
# the server (deploy/ubuntu/README.md), with /etc/slowbooks, whose secrets a
# restored company needs.
# ============================================================================
set -uo pipefail
ETC=/etc/slowbooks
OUT=/var/backups/slowbooks
KEEP="${KEEP:-30}"
STAMP=$(date +%Y%m%d_%H%M%S)
status=0
umask 077
mkdir -p "$OUT"
for env in "$ETC"/*.env; do
    [ -e "$env" ] || continue
    key=$(basename "$env" .env)
    db=$(grep -E '^DATABASE_URL=' "$env" | head -1 | sed -E 's#.*/([^/?]+)(\?.*)?$#\1#')
    [ -n "$db" ] || { echo "$key: no DATABASE_URL in $env" >&2; status=1; continue; }
    mkdir -p "$OUT/$key"
    file="$OUT/$key/${key}_${STAMP}.dump"
    if (cd /tmp && runuser -u postgres -- pg_dump -Fc "$db") >"$file.part"; then
        mv "$file.part" "$file"
        echo "$key: $file ($(du -h "$file" | cut -f1))"
        ls -1t "$OUT/$key"/"${key}"_*.dump 2>/dev/null | tail -n +"$((KEEP + 1))" | xargs -r rm -f
    else
        rm -f "$file.part"
        echo "$key: BACKUP FAILED" >&2
        status=1
    fi
done
exit $status
