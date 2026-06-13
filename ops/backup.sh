#!/bin/sh
set -eu

DATA_DIR="${DATA_DIR:-/app/data}"
DB_PATH="${DB_PATH:-$DATA_DIR/workshop.db}"
BACKUP_DIR="${BACKUP_DIR:-/backups}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-30}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
DB_BACKUP="$BACKUP_DIR/workshop-$STAMP.db"
PHOTO_BACKUP="$BACKUP_DIR/order-photos-$STAMP.tar.gz"

mkdir -p "$BACKUP_DIR"

if [ -f "$DB_PATH" ]; then
    sqlite3 "$DB_PATH" ".timeout 10000" ".backup '$DB_BACKUP'"
fi

if [ -d "$DATA_DIR/order_photos" ]; then
    tar -C "$DATA_DIR" -czf "$PHOTO_BACKUP" order_photos
fi

find "$BACKUP_DIR" -type f \( -name 'workshop-*.db' -o -name 'order-photos-*.tar.gz' \) -mtime "+$RETENTION_DAYS" -delete
printf 'Backup completed: %s\n' "$STAMP"
