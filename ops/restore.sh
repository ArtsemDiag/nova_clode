#!/bin/sh
set -eu

if [ "$#" -lt 1 ] || [ "$#" -gt 2 ]; then
    echo "Usage: restore.sh DATABASE_BACKUP [PHOTOS_BACKUP]" >&2
    exit 2
fi

DATA_DIR="${DATA_DIR:-/app/data}"
DB_PATH="${DB_PATH:-$DATA_DIR/workshop.db}"
DATABASE_BACKUP="$1"
PHOTOS_BACKUP="${2:-}"

if [ ! -f "$DATABASE_BACKUP" ]; then
    echo "Database backup not found: $DATABASE_BACKUP" >&2
    exit 1
fi

mkdir -p "$DATA_DIR"
cp "$DATABASE_BACKUP" "$DB_PATH"
rm -f "$DB_PATH-wal" "$DB_PATH-shm"

if [ -n "$PHOTOS_BACKUP" ]; then
    if [ ! -f "$PHOTOS_BACKUP" ]; then
        echo "Photo backup not found: $PHOTOS_BACKUP" >&2
        exit 1
    fi
    rm -rf "$DATA_DIR/order_photos"
    tar -C "$DATA_DIR" -xzf "$PHOTOS_BACKUP"
fi

echo "Restore completed. Start the application and verify /api/health."
