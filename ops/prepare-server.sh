#!/bin/sh
set -eu

if [ "$(id -u)" -ne 0 ]; then
    echo "Run this script with sudo: sudo ./ops/prepare-server.sh" >&2
    exit 1
fi

mkdir -p backups
chown 10001:65534 backups
chmod 700 backups

if [ ! -f .env ]; then
    cp .env.example .env
    chmod 600 .env
    echo "Created .env. Set APP_DOMAIN and INITIAL_ADMIN_PASSWORD before starting."
else
    chmod 600 .env
    echo ".env already exists; permissions were refreshed."
fi

echo "Server directories are ready."
