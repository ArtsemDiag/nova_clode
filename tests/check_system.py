#!/usr/bin/env python3
import json
import os
import sqlite3
import sys
import urllib.error
import urllib.request
import uuid
from datetime import date, datetime, timedelta
from http.cookiejar import CookieJar
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.server import DB_PATH, NOTIFICATION_DEFAULTS, notification_candidates, parse_hart_purchase_xml, parse_registration_document


BASE = os.environ.get("API_BASE", "http://127.0.0.1:8080/api")
ROOT = Path(__file__).resolve().parents[1]


def hart_xml(number="31/29/2026/0016040", code="073 047", quantity=4):
    return f'''<?xml version="1.0" encoding="utf-8"?>
<DocumentElement><nag><sprzedawca_naz>HART Sp. z o.o.</sprzedawca_naz><sprzedawca_nip>7542748922</sprzedawca_nip>
<nabywca_naz>TEST</nabywca_naz><rod_d_kod>FRA</rod_d_kod><wal_kod>PLN</wal_kod><numer>{number}</numer>
<dat_w>2026-05-28</dat_w><dat_pl>2026-06-11</dat_pl><dat_spr>2026-05-23</dat_spr><war_n>{quantity * 10:.2f}</war_n><war_b>{quantity * 12.3:.2f}</war_b><war_v>{quantity * 2.3:.2f}</war_v></nag>
<poz><lp>1</lp><tow_kod>{code}</tow_kod><indeks>109171</indeks><kod_kre>3374650290409</kod_kre>
<nazwa>(GTU_03) OLEJ 5W30 TEST 4L</nazwa><opis>OLEJ TEST</opis><ilosc>{quantity}</ilosc><cena>10</cena><cenadet>10</cenadet><vat>23</vat><nr_wz>WZ-TEST</nr_wz></poz></DocumentElement>'''


def check(condition, message):
    if not condition:
        raise AssertionError(message)
    print(f"OK  {message}")


class ApiClient:
    def __init__(self):
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))
        self.csrf = ""

    def request(self, path, method="GET", body=None, csrf=True):
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Content-Type": "application/json"}
        if csrf and method != "GET" and self.csrf:
            headers["X-CSRF-Token"] = self.csrf
        request = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
        try:
            with self.opener.open(request, timeout=8) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as exc:
            return exc.code, json.load(exc)

    def login(self, username, password):
        status, payload = self.request("/auth/login", "POST", {"username": username, "password": password}, csrf=False)
        if status == 200:
            self.csrf = payload["csrf_token"]
        return status, payload


def initial_admin_credentials():
    path = Path(os.environ.get("DATA_DIR", ROOT / "data")) / "initial-admin.txt"
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        key, value = line.split(":", 1)
        values[key.strip()] = value.strip()
    return values["login"], values["password"]


def parser_checks():
    parsed = parse_registration_document([
        {"text": "PCH PM85", "y": 0.50, "confidence": 1},
        {"text": "D.1 VOLKSWAGEN", "y": 0.46, "confidence": 1},
        {"text": "D.3 TOURAN", "y": 0.37, "confidence": 1},
        {"text": "E WVGZZZ1TZEW010883", "y": 0.33, "confidence": 1},
        {"text": "P.1 1968", "y": 0.25, "confidence": 1},
        {"text": "B 27.08.2013", "y": 0.60, "confidence": 1},
        {"text": "25.04.2024", "y": 0.20, "confidence": 1},
    ])
    check(parsed["registration"] == "PCH PM85" and parsed["vin"] == "WVGZZZ1TZEW010883", "parser odczytuje rejestrację i VIN")
    check(parsed["make"] == "VOLKSWAGEN" and parsed["model"] == "TOURAN" and parsed["engine_capacity"] == "1968", "parser odczytuje dane pojazdu")
    check(parsed["year"] == "2013", "parser wybiera najwcześniejszy rok z pola B")
    purchase = parse_hart_purchase_xml(hart_xml())
    check(purchase["supplier"] == "HART Sp. z o.o." and purchase["net"] == 40, "parser rozpoznaje nagłówek XML HART")
    check(purchase["items"][0]["sku"] == "HART-073047" and purchase["items"][0]["barcode"] == "3374650290409", "parser rozpoznaje część, indeks i EAN HART")
    now = datetime(2026, 6, 13, 12, 0)
    settings = {**NOTIFICATION_DEFAULTS, "enabled": 1, "quiet_start": "22:00", "quiet_end": "06:00"}
    order = {
        "id": 9001, "number": "ZL/TEST/01", "title": "Diagnostyka", "status": "Diagnostyka",
        "registration": "TEST 1", "client_name": "Klient", "client_phone": "+48123456789",
        "employee_name": "Diagnosta", "created_at": (now - timedelta(hours=6)).isoformat(),
        "updated_at": (now - timedelta(hours=6)).isoformat(), "due_at": None,
    }
    candidates = notification_candidates([order], settings, [], now)
    check(len(candidates) == 1 and candidates[0]["rule_key"] == "diagnostic_stale", "monitor wykrywa diagnostykę bez zmian")
    deliveries = [{"order_id": order["id"], "rule_key": "diagnostic_stale", "sent_at": (now - timedelta(hours=1)).isoformat()}]
    check(not notification_candidates([order], settings, deliveries, now), "monitor nie powtarza powiadomienia przed końcem cooldown")
    check(not notification_candidates([order], settings, [], now.replace(hour=23)), "monitor respektuje ciszę nocną")


def cleanup(marker):
    with sqlite3.connect(DB_PATH) as db:
        client_ids = [row[0] for row in db.execute("SELECT id FROM clients WHERE name=?", (marker,))]
        if client_ids:
            placeholders = ",".join("?" for _ in client_ids)
            db.execute(f"DELETE FROM invoices WHERE client_id IN ({placeholders})", client_ids)
            db.execute(f"DELETE FROM order_items WHERE order_id IN (SELECT id FROM orders WHERE client_id IN ({placeholders}))", client_ids)
            db.execute(f"DELETE FROM orders WHERE client_id IN ({placeholders})", client_ids)
            db.execute(f"DELETE FROM vehicles WHERE client_id IN ({placeholders})", client_ids)
            db.execute(f"DELETE FROM clients WHERE id IN ({placeholders})", client_ids)
        purchase_ids = [row[0] for row in db.execute("SELECT id FROM purchases WHERE supplier=? OR number LIKE ?", (marker, marker + "%"))]
        if purchase_ids:
            placeholders = ",".join("?" for _ in purchase_ids)
            db.execute(f"DELETE FROM purchase_items WHERE purchase_id IN ({placeholders})", purchase_ids)
            db.execute(f"DELETE FROM purchases WHERE id IN ({placeholders})", purchase_ids)
        db.execute("DELETE FROM inventory WHERE sku=? OR sku LIKE 'TEST-%' OR sku LIKE 'HART-TEST-%'", (marker,))
        db.execute("DELETE FROM app_users WHERE username LIKE ?", (marker.lower() + "%",))
        db.execute("DELETE FROM login_attempts WHERE identifier LIKE ?", ("%" + marker.lower() + "%",))
        db.execute("DELETE FROM employees WHERE name=?", (marker,))
        db.commit()


def main():
    parser_checks()
    marker = f"TEST-{uuid.uuid4().hex[:8]}"
    admin = ApiClient()
    advisor = ApiClient()
    worker = ApiClient()
    anonymous = ApiClient()
    try:
        status, health = anonymous.request("/health")
        check(status == 200 and health.get("status") == "ok" and health.get("database") == "ready", "publiczny healthcheck potwierdza gotowość serwera")
        status, _ = anonymous.request("/bootstrap")
        check(status == 401, "niezalogowane API jest zablokowane")
        for _ in range(5):
            status, _ = anonymous.request("/auth/login", "POST", {"username": marker.lower() + ".blocked", "password": "0000"}, csrf=False)
        status, blocked = anonymous.request("/auth/login", "POST", {"username": marker.lower() + ".blocked", "password": "0000"}, csrf=False)
        check(status == 429 and blocked.get("code") == "LOGIN_RATE_LIMIT", "serwer trwale blokuje automatyczne zgadywanie PIN-u")

        admin_login, admin_password = initial_admin_credentials()
        status, session = admin.login(admin_login, admin_password)
        check(status == 200 and session["user"]["role"] == "admin", "administrator może się zalogować")

        status, bootstrap = admin.request("/bootstrap")
        check(status == 200 and all(key in bootstrap for key in ("clients", "vehicles", "employees")), "chronione API odpowiada administratorowi")
        status, notification_settings = admin.request("/admin/notification-settings")
        check(status == 200 and "telegram_target" in notification_settings and "cooldown_hours" in notification_settings, "administrator widzi ustawienia powiadomień Hermes")
        status, integration_denied = anonymous.request("/integrations/hermes/notifications")
        check(status == 401 and integration_denied.get("code") == "INTEGRATION_AUTH_FAILED", "endpoint Hermes wymaga osobnego tokenu integracji")
        status, employee = admin.request("/admin/employees", "POST", {
            "name": marker, "role": "Mechanik testowy", "color": "#2563eb", "hourly_rate": 50, "labor_commission": 10,
        })
        check(status == 201 and employee.get("id"), "administrator ustawia pracownika i zasady wynagrodzenia")

        advisor_password = "2468"
        status, created_user = admin.request("/admin/users", "POST", {
            "username": marker.lower(), "display_name": "Doradca testowy", "role": "advisor", "password": advisor_password,
        })
        check(status == 201 and created_user.get("id"), "administrator tworzy konto doradcy")

        worker_username = marker.lower() + ".w"
        status, _ = admin.request("/admin/users", "POST", {
            "username": worker_username, "display_name": "Mechanik testowy", "role": "worker", "password": "Mechanik2026!",
            "employee_id": employee["id"],
        })
        check(status == 400, "konto pracownika wymaga czterocyfrowego PIN-u")
        status, created_worker = admin.request("/admin/users", "POST", {
            "username": worker_username, "display_name": "Mechanik testowy", "role": "worker", "password": "1357",
            "employee_id": employee["id"],
        })
        check(status == 201 and created_worker.get("id"), "administrator tworzy konto pracownika z PIN-em")

        status, session = advisor.login(marker.lower(), advisor_password)
        check(status == 200 and session["user"]["role"] == "advisor", "doradca może się zalogować")
        status, _ = advisor.request("/admin/users")
        check(status == 403, "doradca nie ma dostępu do administracji")
        status, _ = advisor.request("/admin/reports")
        check(status == 403, "doradca nie ma dostępu do raportów finansowych")

        status, _ = advisor.request("/inventory", "POST", {"sku": marker, "name": "Test CSRF", "category": "Test"}, csrf=False)
        check(status == 403, "modyfikacja bez tokenu CSRF jest blokowana")
        status, stock = advisor.request("/inventory", "POST", {
            "sku": marker, "name": "Część testowa", "category": "Test", "quantity": 2, "purchase_price": 10, "sale_price": 25,
        })
        check(status == 201 and stock.get("id"), "doradca może dodać część do magazynu")
        status, _ = advisor.request(f"/inventory/{stock['id']}", "PATCH", {"delta": 1})
        check(status == 200, "doradca może zmienić stan magazynowy")

        status, client = advisor.request("/clients", "POST", {
            "name": marker, "phone": "+48 500 000 000", "registration": marker[-8:], "make": "Test", "model": "Auto",
            "vin": "TESTVIN00000000001", "engine_capacity": 1968,
        })
        check(status == 201 and client.get("vehicle_id"), "doradca może dodać klienta z pojazdem")
        status, client_detail = advisor.request(f"/clients/{client['id']}")
        check(status == 200 and client_detail["vehicles"][0]["engine_capacity"] == 1968, "skanowana pojemność silnika zapisuje się z nowym klientem")
        today = date.today().isoformat()
        status, order = advisor.request("/orders", "POST", {
            "client_id": client["id"], "vehicle_id": client["vehicle_id"], "employee_id": employee["id"], "title": "Test uprawnień",
            "due_at": f"{today}T15:30",
        })
        check(status == 201 and order.get("id"), "doradca może utworzyć zlecenie")
        status, open_count = advisor.request("/order-count")
        check(status == 200 and open_count["unfinished"] >= 1, "menu pokazuje liczbę niezakończonych zleceń")
        status, _ = advisor.request(f"/orders/{order['id']}", "PATCH", {"released_at": f"{today}T17:00", "items": [
            {"kind": "service", "name": "Diagnostyka", "quantity": 1, "unit_price": 100},
            {"kind": "part", "name": "Część testowa", "sku": marker, "quantity": 1, "unit_price": 25},
        ]})
        check(status == 200, "doradca może dodawać prace i części do zlecenia")
        status, stock_items = advisor.request("/inventory")
        test_stock = next(item for item in stock_items if item["sku"] == marker.upper())
        check(test_stock["quantity"] == 2, "część dodana do zlecenia pomniejsza stan magazynu")
        status, _ = advisor.request(f"/orders/{order['id']}", "PATCH", {"items": [
            {"kind": "service", "name": "Diagnostyka", "quantity": 1, "unit_price": 100},
            {"kind": "part", "name": "Część testowa", "sku": marker, "quantity": 2, "unit_price": 25},
        ]})
        status, stock_items = advisor.request("/inventory")
        test_stock = next(item for item in stock_items if item["sku"] == marker.upper())
        check(test_stock["quantity"] == 1, "zmiana ilości części rozlicza tylko różnicę magazynową")
        status, _ = advisor.request(f"/orders/{order['id']}", "PATCH", {"items": [
            {"kind": "service", "name": "Diagnostyka", "quantity": 1, "unit_price": 100},
            {"kind": "part", "name": "Część testowa", "sku": marker, "quantity": 1, "unit_price": 25},
        ]})
        status, calendar = advisor.request(f"/appointments?date={today}")
        check(status == 200 and any(item.get("order_id") == order["id"] and item.get("event_kind") == "Planowane zakończenie" for item in calendar), "termin zlecenia pojawia się w kalendarzu")
        check(any(item.get("order_id") == order["id"] and item.get("event_kind") == "Wydanie pojazdu" for item in calendar), "data wydania pojazdu pojawia się w kalendarzu")
        status, calendar_range = advisor.request(f"/appointments?date_from={today}&date_to={today}")
        check(status == 200 and len(calendar_range) >= 2, "terminarz obsługuje widok zakresu dla kalendarza miesięcznego")
        status, detail = advisor.request(f"/orders/{order['id']}")
        check(status == 200 and len(detail["items"]) == 2 and detail["photo_limit"] == 10, "karta zlecenia zapisuje pozycje i galerię")

        hart_document = hart_xml(number=f"{marker}/HART", code=marker, quantity=4)
        status, hart_preview = admin.request("/purchases/import/preview", "POST", {"xml": hart_document})
        check(status == 200 and len(hart_preview["items"]) == 1 and hart_preview["orders"], "administrator widzi podgląd XML HART i aktywne zlecenia")
        status, hart_import = admin.request("/purchases/import/commit", "POST", {"xml": hart_document, "decisions": [{
            "position": 0, "sale_price": 18, "allocations": [{"order_id": order["id"], "quantity": 2}],
        }]})
        check(status == 201 and hart_import.get("allocated_orders") == 1, "import HART przydziela część dostawy do zlecenia")
        status, stock_items = admin.request("/inventory")
        check(status == 200 and isinstance(stock_items, list), "administrator odczytuje magazyn po imporcie HART")
        hart_sku = f"HART-{marker.upper()}"
        hart_stock = next((item for item in stock_items if item["sku"] == hart_sku), None)
        check(hart_stock is not None, f"zaimportowana pozycja HART istnieje w magazynie: {[item['sku'] for item in stock_items]}")
        check(hart_stock["quantity"] == 2 and hart_stock["purchase_price"] == 10 and hart_stock["sale_price"] == 18, "nieprzydzielona część dostawy HART pozostaje na magazynie")
        status, detail = advisor.request(f"/orders/{order['id']}")
        hart_order_item = next(item for item in detail["items"] if item["sku"] == hart_sku)
        check(hart_order_item["quantity"] == 2 and hart_order_item["unit_price"] == 18 and hart_order_item["purchase_item_id"], "część HART trafia do zlecenia z ustaloną ceną sprzedaży i źródłem")
        status, _ = advisor.request(f"/orders/{order['id']}", "PATCH", {"items": [{
            "kind": item["kind"], "name": item["name"], "sku": item["sku"], "quantity": item["quantity"],
            "unit_price": item["unit_price"], "purchase_item_id": item.get("purchase_item_id"),
        } for item in detail["items"]]})
        check(status == 200, "ponowny zapis zlecenia zachowuje importowane części HART")
        status, stock_items = admin.request("/inventory")
        hart_stock = next(item for item in stock_items if item["sku"] == hart_sku)
        check(hart_stock["quantity"] == 2, "ponowny zapis zlecenia nie zmienia pozostałości dostawy HART")
        expected_completed_turnover = detail["net_total"]
        status, duplicate_hart = admin.request("/purchases/import/preview", "POST", {"xml": hart_document})
        check(status == 400 and "już" in duplicate_hart.get("error", ""), "ten sam XML HART nie może zostać zaimportowany ponownie")

        status, hidden_order = advisor.request("/orders", "POST", {
            "client_id": client["id"], "vehicle_id": client["vehicle_id"], "title": "Zlecenie bez przypisania",
        })
        check(status == 201 and hidden_order.get("id"), "doradca może utworzyć nieprzypisane zlecenie")

        status, session = worker.login(worker_username, "1357")
        check(status == 200 and session["user"]["role"] == "worker", "pracownik może zalogować się czterocyfrowym PIN-em")
        status, worker_orders = worker.request("/orders")
        check(status == 200 and [item["id"] for item in worker_orders] == [order["id"]], "pracownik widzi tylko własne aktywne zlecenia")
        check("net_total" not in worker_orders[0], "lista pracownika nie ujawnia wartości finansowych")
        status, worker_detail = worker.request(f"/orders/{order['id']}")
        check(status == 200 and "net_total" not in worker_detail and "unit_price" not in worker_detail["items"][0], "karta pracownika nie ujawnia cen")
        status, _ = worker.request(f"/orders/{hidden_order['id']}")
        check(status == 404, "pracownik nie może otworzyć cudzego lub nieprzypisanego zlecenia")
        status, worker_stock = worker.request("/inventory")
        check(status == 200 and "purchase_price" not in worker_stock[0] and "sale_price" not in worker_stock[0], "magazyn pracownika nie ujawnia cen")
        status, _ = worker.request("/admin/reports")
        check(status == 403, "pracownik nie ma dostępu do raportów")
        status, _ = worker.request("/orders", "POST", {
            "client_id": client["id"], "vehicle_id": client["vehicle_id"], "title": "Niedozwolone zlecenie",
        })
        check(status == 403, "pracownik nie może tworzyć zleceń")
        status, _ = worker.request(f"/inventory/{stock['id']}", "PATCH", {"delta": 1})
        check(status == 403, "pracownik nie może zmieniać magazynu")
        status, _ = worker.request(f"/orders/{order['id']}", "PATCH", {"status": "W realizacji"})
        check(status == 200, "pracownik może aktualizować status własnego zlecenia")

        status, users = admin.request("/admin/users")
        check(status == 200 and any(user["username"] == marker.lower() for user in users), "administrator widzi konta użytkowników")
        status, invoice = admin.request("/invoices", "POST", {
            "client_id": client["id"], "order_id": order["id"], "kind": "FV", "issued_at": today,
            "due_at": today, "vat": 23, "status": "Do zapłaty",
        })
        check(status == 201 and invoice.get("number"), "administrator wystawia dokument sprzedaży ze zlecenia")
        status, purchase = admin.request("/purchases", "POST", {
            "number": marker, "supplier": marker, "supplier_nip": "1234567890", "issued_at": today, "due_at": today, "vat": 23,
            "items": [{"sku": marker, "name": "Część testowa", "category": "Test", "quantity": 2, "unit_price": 9, "sale_price": 25}],
        })
        check(status == 201 and purchase.get("id"), "zakup przyjmuje pozycje magazynowe")
        status, purchase_detail = admin.request(f"/purchases/{purchase['id']}")
        check(status == 200 and len(purchase_detail["items"]) == 1 and purchase_detail["net"] == 18, "dokument zakupu jest gotowy do podglądu i eksportu XML")
        status, stock_items = admin.request("/inventory")
        test_stock = next(item for item in stock_items if item["sku"] == marker.upper())
        check(test_stock["quantity"] == 4, "zakup automatycznie zwiększa stan magazynowy")
        status, report = admin.request(f"/admin/reports?from={today}&to={today}")
        check(status == 200 and report["summary"]["parts_cost"] >= 10 and report["summary"]["parts_revenue"] >= 25, f"raport utrwala zakup i sprzedaż części: {report.get('summary')}")
        employee_report = next(item for item in report["employees"] if item["employee_id"] == employee["id"])
        check(employee_report["labor_revenue"] >= 100 and employee_report["labor_units"] >= 1, "raport liczy wypracowaną wartość pracownika")
        check(employee_report["estimated_earnings"] >= 60, "raport oblicza wynagrodzenie według stawki i premii")
        status, clients_before_close = advisor.request("/clients")
        tested_client = next(item for item in clients_before_close if item["id"] == client["id"])
        check(status == 200 and tested_client["lifetime_value"] == 0, "obrót klienta pomija niezakończone zlecenie nawet po wystawieniu faktury")
        status, count_before_close = advisor.request("/order-count")
        status, _ = advisor.request(f"/orders/{order['id']}", "PATCH", {"status": "Zakończone"})
        check(status == 200, "doradca może zamknąć zlecenie")
        status, clients_after_close = advisor.request("/clients")
        tested_client = next(item for item in clients_after_close if item["id"] == client["id"])
        check(status == 200 and tested_client["lifetime_value"] == expected_completed_turnover, "obrót klienta sumuje wartość zakończonych zleceń")
        status, locked_order = advisor.request(f"/orders/{order['id']}", "PATCH", {"status": "W realizacji"})
        check(status == 400 and "administrator" in locked_order.get("error", "").lower(), "doradca nie może ponownie otworzyć zakończonego zlecenia")
        status, closed_count = advisor.request("/order-count")
        check(status == 200 and closed_count["unfinished"] == count_before_close["unfinished"] - 1, "licznik maleje po zamknięciu zlecenia")
        status, worker_orders = worker.request("/orders")
        check(status == 200 and not worker_orders, "zamknięte zlecenie znika z konta pracownika")
        status, _ = admin.request(f"/orders/{order['id']}", "PATCH", {"status": "W realizacji"})
        check(status == 200, "administrator może ponownie otworzyć zakończone zlecenie")
        status, _ = admin.request(f"/orders/{order['id']}", "PATCH", {"status": "Zakończone"})
        check(status == 200, "administrator może ponownie zakończyć otwarte zlecenie")
        status, _ = advisor.request("/auth/logout", "POST", {})
        check(status == 200, "doradca może bezpiecznie zakończyć sesję")
        status, _ = advisor.request("/bootstrap")
        check(status == 401, "wylogowana sesja nie ma już dostępu do API")
        print("\nSystem check: PASS")
    finally:
        cleanup(marker)


if __name__ == "__main__":
    try:
        main()
    except (AssertionError, urllib.error.URLError, KeyError, OSError) as exc:
        print(f"FAIL {exc}", file=sys.stderr)
        raise SystemExit(1)
