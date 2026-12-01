#!/bin/bash
# ============================================================================
# Back up both companies: one dated pg_dump per company database, gzipped.
# Run on the server from this folder, by hand or nightly from cron:
#
#   0 2 * * *  /home/books/slowbooks/deploy/two-companies/backup.sh >> /home/books/backup.log 2>&1
#
#   BACKUP_DIR  where the files go (default ./backups next to this script)
#   KEEP        how many to keep per company (default 30)
#
# A dump on the same disk is not a backup: copy BACKUP_DIR off the machine
# (rclone, scp; README.md has examples), and keep .env with it.
# ============================================================================
set -euo pipefail
cd "$(dirname "$0")"

set -a; . ./.env; set +a
BACKUP_DIR="${BACKUP_DIR:-$PWD/backups}"
KEEP="${KEEP:-30}"
STAMP=$(date +%Y%m%d_%H%M%S)
mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"

status=0
for key in us uae; do
    KEY=$(echo "$key" | tr '[:lower:]' '[:upper:]')
    db_var="${KEY}_DB_NAME"
    db="${!db_var}"
    out="$BACKUP_DIR/${key}_${db}_${STAMP}.dump"
    # pg_dump's custom format: what Settings -> Backups -> Restore takes, and
    # pg_restore reads. Run inside the postgres container, as its administrator.
    if docker compose exec -T postgres pg_dump -U "${POSTGRES_USER:-postgres}" -Fc "$db" > "$out.part"; then
        mv "$out.part" "$out"
        chmod 600 "$out"
        echo "$(date -u +%FT%TZ) $key: $out ($(du -h "$out" | cut -f1))"
        ls -1t "$BACKUP_DIR"/${key}_*.dump 2>/dev/null | tail -n +"$((KEEP + 1))" | xargs -r rm -f
    else
        rm -f "$out.part"
        echo "$(date -u +%FT%TZ) $key: BACKUP FAILED" >&2
        status=1
    fi
done
exit $status
