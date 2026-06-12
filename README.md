# Nova Workshop CRM

Lokalna aplikacja do kompleksowego zarządzania warsztatem samochodowym, zbudowana na podstawie zakresu funkcjonalnego eSOWA.

## Uruchomienie

Wymagany jest tylko Python 3.10+.

```bash
python3 backend/server.py
```

Następnie otwórz `http://127.0.0.1:8080`.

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

Skanowanie dokumentu korzysta z Apple Vision i działa lokalnie na macOS. Zdjęcie jest usuwane natychmiast po rozpoznaniu; przed zapisaniem użytkownik zawsze potwierdza odczytane dane.

Tryb kamery kontroluje jasność i ostrość kadru, wycina obszar ramki dokumentu oraz czeka, aż numer rejestracyjny, marka, model i VIN zostaną odczytane identycznie co najmniej trzy razy. Samochód można również dodać ręcznie z karty klienta lub bezpośrednio podczas tworzenia zlecenia.

Dane są zapisywane w `data/workshop.db`. Pusta baza pozostaje pusta. Demonstracyjne dane można świadomie załadować, uruchamiając serwer z `LOAD_DEMO_DATA=1`.

Zdjęcia zleceń są zapisywane w `data/order_photos`. Do pracy z telefonu aplikacja musi być udostępniona przez HTTPS; kamera mobilna może być blokowana na zwykłym HTTP. Serwer można wystawić za reverse proxy przez `HOST=0.0.0.0 PORT=8080 COOKIE_SECURE=1 python3 backend/server.py`. Przed publicznym wdrożeniem wymagane są HTTPS, kopie zapasowe bazy i katalogu zdjęć oraz ograniczenie dostępu do samego serwera. Moduł Apple Vision wymaga hosta macOS; na serwerze Linux należy zastąpić go wieloplatformowym lub zewnętrznym OCR.

Przy pierwszym uruchomieniu tworzony jest administrator `admin` z losowym hasłem zapisanym w chronionym pliku `data/initial-admin.txt`. Po pierwszym logowaniu należy zmienić hasło w panelu Administracja. Własne hasło startowe można ustawić jednorazowo przez `INITIAL_ADMIN_PASSWORD`; musi mieć co najmniej 10 znaków, literę i cyfrę.

Administrator zarządza wszystkimi danymi, kontami i pracownikami oraz loguje się pełnym hasłem. Doradca używa czterocyfrowego PIN-u i może obsługiwać klientów i samochody, tworzyć oraz edytować zlecenia, przydzielać wykonawcę, dodawać prace i części, skanować dokumenty, dodawać zdjęcia oraz pracować ze stanami magazynowymi.

Konto pracownika jest obowiązkowo powiązane z kartą pracownika i również używa czterocyfrowego PIN-u. Po zalogowaniu widoczne są wyłącznie moduły Zlecenia, Terminarz, Klienci i Magazyn. Pracownik otrzymuje tylko własne aktywne zlecenia, bez cen i raportów; może zmienić ich status oraz dodać dokumentację fotograficzną. Ograniczenia są egzekwowane po stronie interfejsu i API.

## Test systemowy

Przy uruchomionym serwerze:

```bash
python3 tests/check_system.py
```
