# Nova Workshop CRM

Aplikacja przeglądarkowa do kompleksowego zarządzania warsztatem samochodowym. Może działać lokalnie na macOS albo jako całodobowa wersja serwerowa dostępna przez HTTPS z komputerów i telefonów.

## Uruchomienie

Wymagany jest tylko Python 3.10+.

```bash
python3 backend/server.py
```

Następnie otwórz `http://127.0.0.1:8080`.

## Wersja serwerowa

Gotowa konfiguracja produkcyjna znajduje się w `compose.yaml` i obejmuje:

- aplikację i API pod jednym adresem,
- automatyczny HTTPS przez Caddy,
- trwały wolumen bazy SQLite i zdjęć,
- Tesseract OCR działający na serwerze Linux,
- automatyczne kopie bazy i zdjęć,
- endpoint monitoringu `GET /api/health`,
- automatyczny restart usług po restarcie serwera.
- konfigurowalne powiadomienia Hermes do Telegrama o zbliżających się terminach i zleceniach bez zmian.

Pełna instrukcja wdrożenia, migracji danych i odtwarzania kopii: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

Minimalny start na serwerze z Dockerem:

```bash
sudo ./ops/prepare-server.sh
nano .env
docker compose up -d --build
docker compose ps
```

Po ustawieniu DNS aplikacja będzie dostępna pod adresem z `APP_DOMAIN`, np. `https://nova.twojadomena.pl`, a API pod tym samym adresem w ścieżce `/api/`.

## Moduły

- pulpit operacyjny z KPI i dziennym terminarzem,
- zlecenia warsztatowe, pracownicy, statusy i koszty,
- edytowalna karta zlecenia z pracami, częściami i automatycznym podsumowaniem,
- protokół przyjęcia i wydania pojazdu gotowy do druku i podpisu,
- lokalne rozpoznawanie dowodu rejestracyjnego z kamery lub zdjęcia (A, B, D.1/D.3, E),
- dokumentacja fotograficzna przyjęcia pojazdu: do 10 zdjęć na zlecenie, powiązanie z samochodem i automatyczne usuwanie 30 dni po zamknięciu,
- kartoteka klientów, pojazdów i historii napraw,
- terminarz zespołu,
- magazyn z rezerwacjami, stanami minimalnymi i marżą,
- przechowalnia opon z lokalizacją i kontrolą bieżnika,
- dokumenty sprzedaży, zakupy i należności,
- centrum SMS i szablony wiadomości,
- raporty sprzedaży i rentowności,
- raporty administratora za wybrany okres: zlecenia, pracownicy, prace oraz części z kosztem zakupu, sprzedażą i marżą; druk i eksport CSV,
- globalne wyszukiwanie oraz skróty `Cmd/Ctrl+K`, `N`, `Esc`.
- logowanie, chronione sesje i trzy poziomy dostępu: administrator, doradca oraz pracownik,
- panel administracyjny do zarządzania kontami i kartami pracowników.

Klienta wraz z pojazdem można dodać bezpośrednio podczas tworzenia nowego zlecenia. Po zapisaniu klient jest automatycznie wybierany w rozpoczętym formularzu.

Skanowanie dokumentu korzysta lokalnie z Apple Vision na macOS, a w kontenerze Linux z Tesseract OCR. Zdjęcie jest usuwane natychmiast po rozpoznaniu; przed zapisaniem użytkownik zawsze potwierdza odczytane dane.

Tryb kamery kontroluje jasność i ostrość kadru, wycina obszar ramki dokumentu oraz czeka, aż numer rejestracyjny, marka, model i VIN zostaną odczytane identycznie co najmniej trzy razy. Samochód można również dodać ręcznie z karty klienta lub bezpośrednio podczas tworzenia zlecenia.

Dane lokalne są zapisywane w `data/workshop.db`. Na serwerze ścieżkę ustala `DATA_DIR`, domyślnie `/app/data` w trwałym wolumenie Docker. Pusta baza pozostaje pusta. Demonstracyjne dane można świadomie załadować, uruchamiając serwer z `LOAD_DEMO_DATA=1`.

Zdjęcia zleceń są zapisywane w `data/order_photos` lokalnie albo w tym samym trwałym wolumenie na serwerze. Do pracy z telefonu aplikacja musi być udostępniona przez HTTPS; kamera mobilna jest zwykle blokowana na zwykłym HTTP.

Przy pierwszym uruchomieniu tworzony jest administrator `admin` z losowym hasłem zapisanym w chronionym pliku `data/initial-admin.txt`. Po pierwszym logowaniu należy zmienić hasło w panelu Administracja. Własne hasło startowe można ustawić jednorazowo przez `INITIAL_ADMIN_PASSWORD`; musi mieć co najmniej 10 znaków, literę i cyfrę.

Administrator zarządza wszystkimi danymi, kontami i pracownikami oraz loguje się pełnym hasłem. Doradca używa czterocyfrowego PIN-u i może obsługiwać klientów i samochody, tworzyć oraz edytować zlecenia, przydzielać wykonawcę, dodawać prace i części, skanować dokumenty, dodawać zdjęcia oraz pracować ze stanami magazynowymi.

Konto pracownika jest obowiązkowo powiązane z kartą pracownika i również używa czterocyfrowego PIN-u. Po zalogowaniu widoczne są wyłącznie moduły Zlecenia, Terminarz, Klienci i Magazyn. Pracownik otrzymuje tylko własne aktywne zlecenia, bez cen i raportów; może zmienić ich status oraz dodać dokumentację fotograficzną. Ograniczenia są egzekwowane po stronie interfejsu i API.

## Test systemowy

Przy uruchomionym serwerze:

```bash
python3 tests/check_system.py
```
