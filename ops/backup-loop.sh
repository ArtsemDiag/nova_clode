#!/bin/sh
set -eu

INTERVAL="${BACKUP_INTERVAL_SECONDS:-86400}"

while true; do
    /app/ops/backup.sh
    sleep "$INTERVAL"
done
