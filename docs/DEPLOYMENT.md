# Wdrożenie Nova Workshop CRM na serwerze

## 1. Wymagania

- VPS z Linuxem, minimum 2 CPU, 2 GB RAM i 20 GB dysku,
- publiczny adres IPv4,
- domena lub subdomena, np. `nova.twojadomena.pl`,
- rekord DNS `A` wskazujący domenę na adres VPS,
- otwarte porty TCP `80` i `443` oraz dostęp administracyjny przez SSH,
- Docker Engine z wtyczką Docker Compose.

HTTPS jest obowiązkowy dla bezpiecznego logowania i używania kamery w telefonie. Nie wystawiaj bezpośrednio portu aplikacji `8080` do Internetu.

## 2. Pierwsze uruchomienie

```bash
git clone git@github.com:ArtsemDiag/nova.git
cd nova
git checkout codex/server-v2
sudo ./ops/prepare-server.sh
nano .env
```

W `.env` ustaw co najmniej:

```dotenv
APP_DOMAIN=nova.twojadomena.pl
INITIAL_ADMIN_PASSWORD=SilneHasloStartowe2026
```

Hasło administratora musi mieć minimum 10 znaków, literę i cyfrę. Następnie uruchom usługi:

```bash
docker compose up -d --build
docker compose ps
docker compose logs --tail=100 app caddy
```

Sprawdź:

```bash
curl https://nova.twojadomena.pl/api/health
```

Oczekiwana odpowiedź zawiera `"status":"ok"`. Po pierwszym zalogowaniu zmień hasło administratora w panelu Administracja i usuń wartość `INITIAL_ADMIN_PASSWORD` z `.env`. Usunięcie tej zmiennej nie zmienia istniejącego hasła.

## 3. Adresy

- aplikacja: `https://nova.twojadomena.pl/`
- API: `https://nova.twojadomena.pl/api/`
- monitoring: `https://nova.twojadomena.pl/api/health`

Frontend i API działają pod jednym adresem. Nie trzeba wpisywać osobnego adresu API w przeglądarce.

## 4. Przeniesienie obecnej bazy

Na komputerze warsztatu zatrzymaj lokalny serwer i prześlij dane na VPS:

```bash
scp data/workshop.db user@ADRES_VPS:/tmp/workshop.db
scp -r data/order_photos user@ADRES_VPS:/tmp/order_photos
```

Na VPS zatrzymaj zapisujące usługi i skopiuj dane do wolumenu:

```bash
cd nova
docker compose stop app backup
docker compose run --rm \
  -v /tmp:/import:ro \
  backup sh -c 'cp /import/workshop.db /app/data/workshop.db && rm -f /app/data/workshop.db-wal /app/data/workshop.db-shm && rm -rf /app/data/order_photos && cp -R /import/order_photos /app/data/order_photos'
docker compose up -d
```

Następnie zaloguj się i sprawdź klientów, pojazdy, magazyn oraz zdjęcia.

## 5. Kopie zapasowe

Kontener `backup` wykonuje bezpieczną kopię SQLite i archiwum zdjęć raz dziennie. Pliki trafiają do katalogu ustawionego przez `BACKUP_HOST_PATH`, domyślnie `./backups`, i są przechowywane przez 30 dni.

Ręczna kopia:

```bash
docker compose exec backup /app/ops/backup.sh
ls -lah backups
```

Katalog `backups` powinien być dodatkowo kopiowany poza ten VPS, np. przez backup dostawcy serwera, zaszyfrowany storage lub drugi serwer. Kopia na tym samym dysku nie chroni przed awarią całego VPS.

## 6. Odtwarzanie

Wybierz pasujące pliki bazy i zdjęć z tym samym znacznikiem czasu, potem:

```bash
docker compose stop app backup
docker compose run --rm backup /app/ops/restore.sh \
  /backups/workshop-YYYYMMDDTHHMMSSZ.db \
  /backups/order-photos-YYYYMMDDTHHMMSSZ.tar.gz
docker compose up -d
curl https://nova.twojadomena.pl/api/health
```

## 7. Aktualizacja aplikacji

Przed aktualizacją wykonaj kopię:

```bash
docker compose exec backup /app/ops/backup.sh
git pull --ff-only
docker compose up -d --build
docker compose ps
docker compose logs --tail=100 app
```

Migracje bazy uruchamiają się automatycznie przy starcie aplikacji.

## 8. Diagnostyka

```bash
docker compose ps
docker compose logs -f app
docker compose logs -f caddy
docker compose exec app python -c "import sqlite3; print(sqlite3.connect('/app/data/workshop.db').execute('pragma integrity_check').fetchone()[0])"
```

Wynik kontroli bazy powinien brzmieć `ok`.

## 9. Zalecenia serwerowe

- zezwól w firewallu wyłącznie na SSH, HTTP i HTTPS,
- korzystaj z kluczy SSH zamiast hasła do serwera,
- włącz automatyczne aktualizacje bezpieczeństwa systemu,
- wykonuj snapshot VPS niezależnie od kopii aplikacji,
- regularnie sprawdzaj logi, miejsce na dysku oraz `/api/health`,
- nie zapisuj pliku `.env`, bazy ani kopii zapasowych w Git.

## 10. Powiadomienia Hermes

Nova udostępnia Hermesowi wąski, tylko operacyjny endpoint zabezpieczony osobnym tokenem. Monitor działa co 5 minut i wysyła wiadomości przez istniejącą konfigurację `hermes send`; token bota Telegram nie jest kopiowany do aplikacji.

Ustaw `HERMES_INTEGRATION_TOKEN` w `/opt/nova/.env`, a w `/home/hermes/.hermes/nova-monitor.env` ustaw `NOVA_INTEGRATION_TOKEN` (ten sam token) oraz `NOVA_URL` (publiczny adres aplikacji, np. `https://nova.twojadomena.pl`). Następnie zainstaluj pliki `ops/hermes-order-monitor.service` i `ops/hermes-order-monitor.timer` w katalogu użytkownika Hermes `~/.config/systemd/user/`.

Progi, ciszę nocną, okres bez powtórzeń oraz cel Telegram konfiguruje administrator w panelu Administracja. Cel prywatny ma wartość `telegram`, a grupa format `telegram:-1001234567890`.
