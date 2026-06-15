#!/usr/bin/env python3
import csv
import json
import hashlib
import hmac
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import tempfile
import time
import uuid
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"
DATA_DIR = Path(os.environ.get("DATA_DIR", str(ROOT / "data"))).expanduser().resolve()
DB_PATH = Path(os.environ.get("DB_PATH", str(DATA_DIR / "workshop.db"))).expanduser().resolve()
OCR_SOURCE = ROOT / "backend" / "recognize_document.m"
OCR_BINARY = DATA_DIR / "recognize_document"
PHOTO_DIR = DATA_DIR / "order_photos"
APP_VERSION = os.environ.get("APP_VERSION", "development")
OCR_ENGINE = os.environ.get("OCR_ENGINE", "auto").strip().lower()
OCR_LANG = os.environ.get("OCR_LANG", "pol+eng").strip() or "pol+eng"
MAX_ORDER_PHOTOS = 10
MAX_PHOTO_SIZE = 15 * 1024 * 1024
MAX_JSON_BODY = 4 * 1024 * 1024
MAX_TEXT_FIELD = 300
SESSION_COOKIE = "nova_session"
SESSION_HOURS = 12
PASSWORD_ITERATIONS = 310_000
ROLE_ADMIN = "admin"
ROLE_ADVISOR = "advisor"
ROLE_WORKER = "worker"
# Moduły (pozycje menu), do których administrator może indywidualnie nadać dostęp.
# Moduł „admin" (Administracja) nie jest konfigurowalny — pozostaje wyłącznie dla roli admin.
CONFIGURABLE_MENU = [
    "dashboard", "orders", "calendar", "clients", "inventory",
    "tires", "sales", "purchases", "messages", "reports",
]
# Domyślny zestaw modułów dla ról nie-administratorskich (preset, który admin może zmienić per użytkownik).
ROLE_DEFAULT_MENU = {
    ROLE_ADVISOR: ["orders", "calendar", "clients", "inventory"],
    ROLE_WORKER: ["orders", "calendar", "clients", "inventory"],
}
# Mapowanie: moduł -> dozwolone (metoda, wzorzec ścieżki) punkty API.
MODULE_ENDPOINTS = {
    "dashboard": [("GET", r"/api/dashboard")],
    "orders": [("GET", r"/api/orders"), ("POST", r"/api/orders"), ("GET", r"/api/orders/\d+"),
               ("PATCH", r"/api/orders/\d+"), ("POST", r"/api/orders/\d+/photos"),
               ("DELETE", r"/api/orders/\d+/photos/\d+"), ("GET", r"/api/order-photos/\d+"),
               ("GET", r"/api/order-count")],
    "calendar": [("GET", r"/api/appointments"), ("POST", r"/api/appointments")],
    "clients": [("GET", r"/api/clients"), ("POST", r"/api/clients"), ("GET", r"/api/clients/\d+"),
                ("PATCH", r"/api/clients/\d+"), ("POST", r"/api/vehicles"), ("PATCH", r"/api/vehicles/\d+"),
                ("POST", r"/api/scan/document")],
    "inventory": [("GET", r"/api/inventory"), ("POST", r"/api/inventory"), ("PATCH", r"/api/inventory/\d+")],
    "tires": [("GET", r"/api/tires")],
    "sales": [("GET", r"/api/invoices"), ("GET", r"/api/invoices/\d+"), ("POST", r"/api/invoices")],
    "purchases": [("GET", r"/api/purchases"), ("GET", r"/api/purchases/\d+"), ("POST", r"/api/purchases"),
                  ("POST", r"/api/purchases/import/preview"), ("POST", r"/api/purchases/import/commit")],
    "messages": [("GET", r"/api/messages"), ("POST", r"/api/messages")],
    "reports": [("GET", r"/api/admin/reports")],
}
# Zapisy dozwolone dla pracownika w obrębie przyznanego modułu (poza tym pracownik ma tylko odczyt).
WORKER_WRITE_ENDPOINTS = [
    ("PATCH", r"/api/orders/\d+"), ("POST", r"/api/orders/\d+/photos"),
    ("DELETE", r"/api/orders/\d+/photos/\d+"),
]
# Punkty dostępne dla każdego zalogowanego użytkownika niezależnie od modułów.
SHARED_ENDPOINTS = [("GET", r"/api/bootstrap"), ("GET", r"/api/search"), ("POST", r"/api/auth/logout")]
ACTIVE_WORKER_STATUSES = ("Nowe", "Diagnostyka", "W realizacji", "Oczekuje na części")
APP_TIMEZONE = os.environ.get("APP_TIMEZONE", "Europe/Warsaw")
HERMES_INTEGRATION_TOKEN = os.environ.get("HERMES_INTEGRATION_TOKEN", "").strip()
NOTIFICATION_DEFAULTS = {
    "enabled": 0,
    "telegram_target": "telegram",
    "due_soon_hours": 4,
    "diagnostic_stale_hours": 4,
    "parts_stale_hours": 24,
    "general_stale_hours": 8,
    "ready_pickup_hours": 4,
    "cooldown_hours": 12,
    "quiet_start": "19:00",
    "quiet_end": "07:00",
}


def local_now():
    try:
        return datetime.now(ZoneInfo(APP_TIMEZONE)).replace(tzinfo=None)
    except Exception:
        return datetime.now()


def local_today():
    # Lokalna data wg APP_TIMEZONE — spójna z created_at zleceń. Na serwerze w UTC
    # zapobiega temu, by zlecenia z późnego wieczora „znikały" z raportu i pulpitu.
    return local_now().date()


def page_args(query, default=100, maximum=500):
    try:
        limit = int(query.get("limit", [str(default)])[0])
    except (ValueError, TypeError):
        limit = default
    try:
        offset = int(query.get("offset", ["0"])[0])
    except (ValueError, TypeError):
        offset = 0
    return max(1, min(limit, maximum)), max(0, offset)


def log_audit(db, user, action, entity_type, entity_id, summary, details=None):
    # Best-effort: zapis do dziennika nie może przerwać operacji biznesowej.
    try:
        db.execute(
            """INSERT INTO audit_log(at,user_id,username,action,entity_type,entity_id,summary,details)
               VALUES(?,?,?,?,?,?,?,?)""",
            (
                local_now().isoformat(timespec="seconds"),
                (user or {}).get("id"), (user or {}).get("username", "") or "",
                action, entity_type, entity_id,
                str(summary or ""),
                json.dumps(details, ensure_ascii=False) if details else None,
            ),
        )
    except Exception:
        pass


def parse_local_datetime(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


def quiet_hours_active(settings, now):
    try:
        start = datetime.strptime(settings["quiet_start"], "%H:%M").time()
        end = datetime.strptime(settings["quiet_end"], "%H:%M").time()
    except (KeyError, TypeError, ValueError):
        return False
    current = now.time()
    if start == end:
        return False
    return current >= start or current < end if start > end else start <= current < end


def notification_rule(order, settings, now):
    due_at = parse_local_datetime(order.get("due_at"))
    updated_at = parse_local_datetime(order.get("updated_at") or order.get("created_at")) or now
    age_hours = max(0, (now - updated_at).total_seconds() / 3600)
    status = order.get("status", "")
    if due_at and due_at < now:
        return "overdue", f"termin minął {due_at:%d.%m %H:%M}", order.get("due_at", "")
    if due_at and due_at <= now + timedelta(hours=float(settings["due_soon_hours"])):
        return "due_soon", f"termin zbliża się: {due_at:%d.%m %H:%M}", order.get("due_at", "")
    stale_rules = {
        "Diagnostyka": ("diagnostic_stale", "brak zmian podczas diagnostyki", "diagnostic_stale_hours"),
        "Oczekuje na części": ("parts_stale", "pojazd długo oczekuje na części", "parts_stale_hours"),
        "Gotowe do odbioru": ("ready_pickup", "należy skontaktować się z klientem w sprawie odbioru", "ready_pickup_hours"),
        "Nowe": ("general_stale", "nowe zlecenie pozostaje bez zmian", "general_stale_hours"),
        "W realizacji": ("general_stale", "zlecenie długo pozostaje bez zmian", "general_stale_hours"),
    }
    rule = stale_rules.get(status)
    if rule and age_hours >= float(settings[rule[2]]):
        return rule[0], f"{rule[1]} ({age_hours:.0f} h)", order.get("updated_at") or order.get("created_at", "")
    return None


def notification_candidates(order_rows, settings, deliveries, now=None):
    now = now or local_now()
    if not settings.get("enabled") or quiet_hours_active(settings, now):
        return []
    cooldown = timedelta(hours=float(settings["cooldown_hours"]))
    recent = {(item["order_id"], item["rule_key"]): parse_local_datetime(item["sent_at"]) for item in deliveries}
    result = []
    for order in order_rows:
        matched = notification_rule(order, settings, now)
        if not matched:
            continue
        rule_key, reason, fingerprint = matched
        last_sent = recent.get((order["id"], rule_key))
        if last_sent and now - last_sent < cooldown:
            continue
        key_source = f'{order["id"]}:{rule_key}:{fingerprint}'
        result.append({
            "key": hashlib.sha256(key_source.encode("utf-8")).hexdigest(),
            "order_id": order["id"], "rule_key": rule_key, "fingerprint": fingerprint,
            "number": order["number"], "title": order["title"], "status": order["status"],
            "registration": order["registration"], "client_name": order["client_name"],
            "client_phone": order.get("client_phone", ""), "employee_name": order.get("employee_name") or "Nieprzypisany",
            "reason": reason, "due_at": order.get("due_at"), "updated_at": order.get("updated_at"),
        })
    return result


def password_hash(password, salt=None):
    salt_bytes = bytes.fromhex(salt) if salt else secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt_bytes, PASSWORD_ITERATIONS)
    return f"pbkdf2_sha256${PASSWORD_ITERATIONS}${salt_bytes.hex()}${digest.hex()}"


def password_valid(password, encoded):
    try:
        algorithm, iterations, salt, expected = encoded.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), int(iterations))
        return hmac.compare_digest(digest.hex(), expected)
    except (ValueError, TypeError):
        return False


def valid_password(password):
    return len(password) >= 10 and any(c.isalpha() for c in password) and any(c.isdigit() for c in password)


def valid_credential(password, role):
    if role == ROLE_ADMIN:
        return valid_password(password)
    return bool(re.fullmatch(r"\d{4}", password))


def credential_error(role):
    if role == ROLE_ADMIN:
        return "Hasło administratora musi mieć co najmniej 10 znaków oraz zawierać literę i cyfrę"
    return "PIN musi składać się dokładnie z 4 cyfr"


def session_token_hash(token):
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def worker_order_filter(alias="o"):
    placeholders = ",".join("?" for _ in ACTIVE_WORKER_STATUSES)
    return f"{alias}.employee_id=? AND {alias}.status IN ({placeholders})"


def user_menu_list(role, menu_access):
    # Administrator zawsze ma pełny dostęp (wszystkie moduły + Administracja).
    if role == ROLE_ADMIN:
        return [*CONFIGURABLE_MENU, "admin"]
    if menu_access:
        try:
            stored = set(json.loads(menu_access))
            return [module for module in CONFIGURABLE_MENU if module in stored]
        except (ValueError, TypeError):
            pass
    return list(ROLE_DEFAULT_MENU.get(role, []))


def menu_access_from_payload(role, menu_value):
    # Administrator zawsze pełny dostęp -> brak ograniczeń (NULL).
    if role == ROLE_ADMIN:
        return None
    if isinstance(menu_value, list):
        return json.dumps(sorted({module for module in menu_value if module in CONFIGURABLE_MENU}))
    return json.dumps(list(ROLE_DEFAULT_MENU.get(role, [])))


def endpoint_module(path, method):
    for module, rules in MODULE_ENDPOINTS.items():
        for allowed_method, pattern in rules:
            if allowed_method == method and re.fullmatch(pattern, path):
                return module
    return None


def matches_endpoint(rules, path, method):
    return any(allowed_method == method and re.fullmatch(pattern, path) for allowed_method, pattern in rules)


def worker_order_params(user):
    return [user["employee_id"], *ACTIVE_WORKER_STATUSES]


class DataConflict(Exception):
    def __init__(self, message, code, details=None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def normalized_person_name(value):
    return re.sub(r"\s+", " ", str(value or "").strip()).casefold()


def normalized_company_name(value):
    return re.sub(r"[^\w]+", "", str(value or "").casefold(), flags=re.UNICODE)


def normalized_nip(value):
    return re.sub(r"\D", "", str(value or ""))


def purchase_category(name):
    value = str(name or "").upper()
    if "OLEJ" in value:
        return "Oleje i płyny"
    if any(token in value for token in ("AMORT", "SWORZEN", "LOZYSKO", "ŁOŻYSKO")):
        return "Zawieszenie"
    if "SONDA" in value:
        return "Układ wydechowy"
    return "Części samochodowe"


def parse_hart_purchase_xml(xml_text):
    raw = str(xml_text or "")
    if not raw.strip() or len(raw.encode("utf-8")) > 2 * 1024 * 1024:
        raise ValueError("Plik XML jest pusty lub przekracza limit 2 MB")
    if re.search(r"<!DOCTYPE|<!ENTITY", raw, re.IGNORECASE):
        raise ValueError("Plik XML zawiera niedozwolone deklaracje")
    try:
        root = ET.fromstring(raw.lstrip("\ufeff"))
    except ET.ParseError as exc:
        raise ValueError(f"Nieprawidłowy plik XML: {exc}") from exc
    if root.tag != "DocumentElement" or root.find("nag") is None:
        raise ValueError("Nie rozpoznano struktury dokumentu HART")

    def fields(node):
        return {child.tag: (child.text or "").strip() for child in node}

    header = fields(root.find("nag"))
    supplier = re.sub(r"\s+", " ", header.get("sprzedawca_naz", "")).strip()
    if "HART" not in supplier.upper():
        raise ValueError("Ten importer obsługuje obecnie pliki XML firmy HART")
    number = header.get("numer", "").strip()
    issued_at = header.get("dat_w", "")[:10]
    due_at = (header.get("dat_pl") or issued_at)[:10]
    date.fromisoformat(issued_at)
    date.fromisoformat(due_at)
    if not number:
        raise ValueError("Dokument nie zawiera numeru")

    items = []
    for position, node in enumerate(root.findall("poz")):
        item = fields(node)
        supplier_sku = re.sub(r"\s+", " ", item.get("tow_kod", "")).strip().upper()
        manufacturer_sku = re.sub(r"\s+", " ", item.get("indeks", "")).strip().upper()
        barcode_match = re.search(r"(?<!\d)(\d{8,14})(?!\d)", item.get("kod_kre", ""))
        barcode = barcode_match.group(1) if barcode_match else ""
        name = re.sub(r"^\(GTU_\d+\)\s*", "", item.get("nazwa", ""), flags=re.IGNORECASE).strip()
        quantity = float(item.get("ilosc") or 0)
        unit_price = float(item.get("cena") or 0)
        vat = float(item.get("vat") or header.get("vat") or 23)
        if not supplier_sku or not name or quantity <= 0 or unit_price < 0 or not 0 <= vat <= 100:
            raise ValueError(f"Pozycja {position + 1} ma nieprawidłowe dane")
        non_stock = bool(re.search(r"OP[ŁL]ATA|TRANSPORT|LOGISTYCZ", name, re.IGNORECASE))
        inventory_sku = "HART-" + re.sub(r"\s+", "", supplier_sku)
        items.append({
            "position": position, "sku": inventory_sku,
            "supplier_sku": supplier_sku, "manufacturer_sku": manufacturer_sku,
            "barcode": barcode, "name": name, "description": item.get("opis", "").strip(),
            "category": "Usługi dostawcy" if non_stock else purchase_category(name),
            "quantity": quantity, "unit_price": unit_price,
            "sale_price": round(unit_price * 1.30, 2), "vat": vat,
            "source_wz": item.get("nr_wz", "").strip(), "stock_item": not non_stock,
        })
    if not items:
        raise ValueError("Dokument nie zawiera pozycji")
    calculated_net = round(sum(item["quantity"] * item["unit_price"] for item in items), 2)
    declared_net = float(header.get("war_n") or calculated_net)
    if abs(calculated_net - declared_net) > 0.02:
        raise ValueError("Suma pozycji nie zgadza się z wartością dokumentu")
    return {
        "source_type": "HART_XML", "source_hash": hashlib.sha256(raw.encode("utf-8")).hexdigest(),
        "number": number, "supplier": supplier, "supplier_nip": normalized_nip(header.get("sprzedawca_nip")),
        "issued_at": issued_at, "sale_at": (header.get("dat_spr") or "")[:10], "due_at": due_at,
        "currency": header.get("wal_kod") or "PLN", "vat": items[0]["vat"],
        "net": calculated_net, "gross": round(float(header.get("war_b") or 0), 2),
        "payment_method": header.get("spo_pl_naz", ""), "items": items,
    }


def normalized_vin(value):
    return re.sub(r"[^A-HJ-NPR-Z0-9]", "", str(value or "").upper())


def valid_image_bytes(data, content_type):
    signatures = {
        "image/jpeg": data.startswith(b"\xff\xd8\xff"),
        "image/png": data.startswith(b"\x89PNG\r\n\x1a\n"),
        "image/webp": data.startswith(b"RIFF") and data[8:12] == b"WEBP",
        "image/heic": len(data) > 12 and data[4:8] == b"ftyp",
        "image/heif": len(data) > 12 and data[4:8] == b"ftyp",
    }
    return signatures.get(content_type, False)


def purge_expired_order_photos(db):
    expired = db.execute("""SELECT p.id,p.stored_name FROM order_photos p
                            JOIN orders o ON o.id=p.order_id
                            WHERE o.closed_at IS NOT NULL AND datetime(o.closed_at,'+30 days') <= datetime('now')""").fetchall()
    for photo in expired:
        try:
            (PHOTO_DIR / Path(photo["stored_name"]).name).unlink(missing_ok=True)
        except OSError:
            pass
    if expired:
        db.executemany("DELETE FROM order_photos WHERE id=?", [(photo["id"],) for photo in expired])


def order_photo_rows(db, order_id):
    photos = rows(db, "SELECT id,order_id,vehicle_id,original_name,content_type,size,created_at FROM order_photos WHERE order_id=? ORDER BY created_at,id", (order_id,))
    for photo in photos:
        photo["url"] = f"/api/order-photos/{photo['id']}"
    return photos


def connection():
    db = sqlite3.connect(DB_PATH, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    db.execute("PRAGMA busy_timeout = 10000")
    return db


def rows(db, sql, params=()):
    return [dict(row) for row in db.execute(sql, params).fetchall()]


def notification_settings(db):
    stored = dict(db.execute("SELECT * FROM notification_settings WHERE id=1").fetchone() or {})
    return {**NOTIFICATION_DEFAULTS, **stored, "enabled": bool(stored.get("enabled", 0))}


def ensure_apple_ocr_binary():
    if OCR_BINARY.exists() and OCR_BINARY.stat().st_mtime >= OCR_SOURCE.stat().st_mtime:
        return
    command = [
        "xcrun", "clang", "-fobjc-arc", "-fblocks", str(OCR_SOURCE), "-o", str(OCR_BINARY),
        "-framework", "Foundation", "-framework", "Vision", "-framework", "ImageIO",
        "-framework", "CoreGraphics", "-framework", "CoreImage",
    ]
    result = subprocess.run(command, capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "Nie udało się przygotować modułu OCR")


def apple_ocr_blocks(image_path):
    ensure_apple_ocr_binary()
    result = subprocess.run([str(OCR_BINARY), str(image_path)], capture_output=True, text=True, timeout=45)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "Nie udało się rozpoznać dokumentu")
    return json.loads(result.stdout).get("blocks", [])


def tesseract_ocr_blocks(image_path):
    executable = shutil.which("tesseract")
    if not executable:
        raise RuntimeError("Na serwerze nie zainstalowano Tesseract OCR")
    prepared_path = None
    source_path = Path(image_path)
    converter = shutil.which("magick") or shutil.which("convert")
    if source_path.suffix.lower() in {".heic", ".heif"}:
        if not converter:
            raise RuntimeError("Obsługa HEIC wymaga ImageMagick; użyj zdjęcia JPEG lub PNG")
        with tempfile.NamedTemporaryFile(dir=DATA_DIR, suffix=".jpg", delete=False) as converted:
            prepared_path = Path(converted.name)
        command = [converter, str(source_path), "-auto-orient", str(prepared_path)]
        converted = subprocess.run(command, capture_output=True, text=True, timeout=30)
        if converted.returncode:
            prepared_path.unlink(missing_ok=True)
            raise RuntimeError(converted.stderr.strip() or "Nie udało się przekonwertować zdjęcia HEIC")
        source_path = prepared_path
    try:
        command = [executable, str(source_path), "stdout", "-l", OCR_LANG, "--psm", "6", "tsv"]
        result = subprocess.run(command, capture_output=True, text=True, timeout=45)
        if result.returncode and OCR_LANG != "eng":
            command[command.index(OCR_LANG)] = "eng"
            result = subprocess.run(command, capture_output=True, text=True, timeout=45)
        if result.returncode:
            raise RuntimeError(result.stderr.strip() or "Tesseract nie rozpoznał dokumentu")
        reader = csv.DictReader(result.stdout.splitlines(), delimiter="\t")
        lines = {}
        page_width = page_height = 1
        for row in reader:
            try:
                width, height = int(row.get("width") or 0), int(row.get("height") or 0)
                left, top = int(row.get("left") or 0), int(row.get("top") or 0)
                level = int(row.get("level") or 0)
            except ValueError:
                continue
            if level == 1:
                page_width, page_height = max(width, 1), max(height, 1)
            text = str(row.get("text") or "").strip()
            if not text:
                continue
            key = tuple(row.get(name, "0") for name in ("page_num", "block_num", "par_num", "line_num"))
            line = lines.setdefault(key, {"words": [], "left": left, "top": top, "right": left + width, "bottom": top + height, "confidence": []})
            line["words"].append(text)
            line["left"], line["top"] = min(line["left"], left), min(line["top"], top)
            line["right"], line["bottom"] = max(line["right"], left + width), max(line["bottom"], top + height)
            try:
                confidence = float(row.get("conf") or -1)
                if confidence >= 0:
                    line["confidence"].append(confidence / 100)
            except ValueError:
                pass
        blocks = []
        for line in lines.values():
            blocks.append({
                "text": " ".join(line["words"]),
                "x": line["left"] / page_width,
                "y": 1 - line["bottom"] / page_height,
                "width": (line["right"] - line["left"]) / page_width,
                "height": (line["bottom"] - line["top"]) / page_height,
                "confidence": sum(line["confidence"]) / len(line["confidence"]) if line["confidence"] else 0,
            })
        if not blocks:
            raise RuntimeError("Nie znaleziono czytelnego tekstu na dokumencie")
        return blocks
    finally:
        if prepared_path:
            prepared_path.unlink(missing_ok=True)


def recognize_document_blocks(image_path):
    if OCR_ENGINE == "apple" or (OCR_ENGINE == "auto" and shutil.which("xcrun")):
        return apple_ocr_blocks(image_path)
    if OCR_ENGINE not in {"auto", "tesseract"}:
        raise RuntimeError(f"Nieobsługiwany silnik OCR: {OCR_ENGINE}")
    return tesseract_ocr_blocks(image_path)


def normalize_document_text(value):
    return re.sub(r"\s+", " ", value.upper().replace("|", "I")).strip()


def parse_registration_document(blocks):
    source_blocks = [block for block in blocks if block.get("text")]
    lines = [normalize_document_text(block.get("text", "")) for block in source_blocks]
    full_text = "\n".join(lines)
    entries = [
        {
            "text": line,
            "x": float(block.get("x", 0)),
            "y": float(block.get("y", 0)),
            "width": float(block.get("width", 0)),
            "height": float(block.get("height", 0)),
        }
        for block, line in zip(source_blocks, lines)
    ]

    def spatial_value(code_pattern):
        for entry in entries:
            inline = re.match(rf"^{code_pattern}\s+(.+)$", entry["text"])
            if inline:
                return inline.group(1).strip(" .:-")

        labels = [entry for entry in entries if re.match(rf"^{code_pattern}\s*$", entry["text"])]
        for label in labels:
            label_center = label["y"] + label["height"] / 2
            candidates = []
            for entry in entries:
                if entry is label or re.match(r"^[A-Z](?:[.,]?\d+)?[.:]?$", entry["text"]):
                    continue
                entry_center = entry["y"] + entry["height"] / 2
                vertical_distance = abs(entry_center - label_center)
                right_edge = label["x"] + label["width"]
                if entry["x"] >= right_edge - 0.012 and vertical_distance <= max(0.035, label["height"] * 1.8):
                    candidates.append((entry["x"] - right_edge + vertical_distance * 4, entry["text"]))
            if candidates:
                return min(candidates, key=lambda item: item[0])[1].strip(" .:-")
        return ""

    vin_sources = lines + [re.sub(r"[^A-HJ-NPR-Z0-9]", "", line) for line in lines]
    vin_matches = []
    for source in vin_sources:
        vin_matches.extend(re.findall(r"\b[A-HJ-NPR-Z0-9]{17}\b", source))
    vin = vin_matches[0] if vin_matches else ""
    if not vin:
        candidate = re.sub(r"[^A-HJ-NPR-Z0-9]", "", spatial_value(r"E[.:]?") or "")
        vin = candidate if len(candidate) == 17 else ""

    registration = ""
    registration_pattern = re.compile(r"\b[A-Z]{1,3}[ -]?[A-Z0-9]{4,6}\b")
    ignored = {"EUROPEJSKA", "POLSKA", "REJESTRACYJNY", "CERTIFICATE", "REGISTRATION"}
    candidates = []
    for block, line in zip(source_blocks, lines):
        for match in registration_pattern.findall(line):
            compact = re.sub(r"\s+", " ", match).strip()
            if any(character.isdigit() for character in compact) and not any(word in compact for word in ignored) and compact != vin:
                candidates.append((float(block.get("y", 0)), compact))
    likely = [item for item in candidates if 0.42 <= item[0] <= 0.62]
    if likely:
        registration = max(likely, key=lambda item: item[0])[1]
    elif candidates:
        registration = candidates[0][1]

    field_a = spatial_value(r"A[.:]?")
    field_a_match = registration_pattern.search(field_a)
    if field_a_match and any(character.isdigit() for character in field_a_match.group(0)):
        registration = field_a_match.group(0).strip()

    def after_code(pattern):
        for line in lines:
            match = re.search(pattern, line)
            if match:
                return match.group(1).strip(" .:-")
        return ""

    make = after_code(r"D[.,]?1\s+(.+)$") or spatial_value(r"D[.,]?1")
    type_variant = after_code(r"D[.,]?2\s+(.+)$") or spatial_value(r"D[.,]?2")
    model = after_code(r"D[.,]?[3S]\s+(.+)$") or spatial_value(r"D[.,]?[3S]")
    engine = after_code(r"P[.,]?1\s+([0-9][0-9 .]*)$") or spatial_value(r"P[.,]?1")
    first_registration = after_code(r"B[.:]?\s+(.+)$") or spatial_value(r"B[.:]?")
    year_match = re.search(r"(?<!\d)((?:19|20)\d{2})(?!\d)", first_registration)
    year = year_match.group(1) if year_match and 1886 <= int(year_match.group(1)) <= date.today().year + 1 else ""
    if not year:
        document_dates = []
        for day_value, month_value, year_value in re.findall(r"(?<!\d)(\d{2})[./-](\d{2})[./-]((?:19|20)\d{2})(?!\d)", full_text):
            try:
                parsed_date = date(int(year_value), int(month_value), int(day_value))
                if 1886 <= parsed_date.year <= date.today().year + 1:
                    document_dates.append(parsed_date)
            except ValueError:
                continue
        if document_dates:
            year = str(min(document_dates).year)
    if engine:
        engine = re.sub(r"\D", "", engine)
    if type_variant in {"---", "--", "-"}:
        type_variant = ""
    model = re.sub(r"[^A-Z0-9 /.-]", "", model).strip()

    confidence_values = [float(block.get("confidence", 0)) for block in blocks]
    return {
        "registration": registration,
        "make": make,
        "model": model,
        "type_variant": type_variant,
        "engine_capacity": engine,
        "year": year,
        "vin": vin,
        "confidence": round(sum(confidence_values) / len(confidence_values), 2) if confidence_values else 0,
        "raw_text": full_text,
    }


def init_db():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with connection() as db:
        db.execute("PRAGMA journal_mode = WAL")
        db.execute("PRAGMA synchronous = NORMAL")
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS clients (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                phone TEXT DEFAULT '',
                email TEXT DEFAULT '',
                company TEXT DEFAULT '',
                nip TEXT DEFAULT '',
                preferred_payment TEXT DEFAULT 'Karta',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS vehicles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                client_id INTEGER NOT NULL REFERENCES clients(id),
                registration TEXT NOT NULL UNIQUE,
                make TEXT NOT NULL,
                model TEXT NOT NULL,
                year INTEGER,
                vin TEXT DEFAULT '',
                engine_capacity INTEGER,
                mileage INTEGER DEFAULT 0,
                notes TEXT DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS employees (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                role TEXT NOT NULL,
                color TEXT NOT NULL,
                hourly_rate REAL NOT NULL DEFAULT 0,
                labor_commission REAL NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS app_users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                display_name TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('admin','advisor','worker')),
                employee_id INTEGER REFERENCES employees(id) ON DELETE SET NULL,
                active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                password_changed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS app_sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                token_hash TEXT NOT NULL UNIQUE,
                user_id INTEGER NOT NULL REFERENCES app_users(id) ON DELETE CASCADE,
                csrf_token TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS login_attempts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                identifier TEXT NOT NULL,
                attempted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS login_attempts_identifier_time
                ON login_attempts(identifier,attempted_at);
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                number TEXT UNIQUE,
                client_id INTEGER NOT NULL REFERENCES clients(id),
                vehicle_id INTEGER NOT NULL REFERENCES vehicles(id),
                employee_id INTEGER REFERENCES employees(id),
                title TEXT NOT NULL,
                description TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'Nowe',
                priority TEXT NOT NULL DEFAULT 'Normalny',
                due_at TEXT,
                labor_net REAL DEFAULT 0,
                parts_net REAL DEFAULT 0,
                intake_mileage INTEGER DEFAULT 0,
                fuel_level TEXT DEFAULT '1/2',
                keys_count INTEGER DEFAULT 1,
                documents TEXT DEFAULT '',
                vehicle_condition TEXT DEFAULT '',
                customer_request TEXT DEFAULT '',
                consent_work INTEGER DEFAULT 1,
                consent_test_drive INTEGER DEFAULT 1,
                consent_price_change INTEGER DEFAULT 1,
                consent_pickup INTEGER DEFAULT 1,
                released_at TEXT,
                release_notes TEXT DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS order_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
                kind TEXT NOT NULL CHECK(kind IN ('service','part')),
                name TEXT NOT NULL,
                sku TEXT DEFAULT '',
                quantity REAL NOT NULL DEFAULT 1,
                unit_price REAL NOT NULL DEFAULT 0,
                purchase_price REAL NOT NULL DEFAULT 0,
                stock_deducted REAL NOT NULL DEFAULT 0,
                purchase_item_id INTEGER REFERENCES purchase_items(id) ON DELETE SET NULL,
                notes TEXT DEFAULT '',
                position INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS order_photos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
                vehicle_id INTEGER NOT NULL REFERENCES vehicles(id),
                original_name TEXT NOT NULL,
                stored_name TEXT NOT NULL UNIQUE,
                content_type TEXT NOT NULL,
                size INTEGER NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TRIGGER IF NOT EXISTS order_photos_limit
            BEFORE INSERT ON order_photos
            WHEN (SELECT COUNT(*) FROM order_photos WHERE order_id=NEW.order_id) >= 10
            BEGIN
                SELECT RAISE(ABORT, 'PHOTO_LIMIT');
            END;
            CREATE TABLE IF NOT EXISTS appointments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                client_id INTEGER NOT NULL REFERENCES clients(id),
                vehicle_id INTEGER NOT NULL REFERENCES vehicles(id),
                employee_id INTEGER REFERENCES employees(id),
                title TEXT NOT NULL,
                starts_at TEXT NOT NULL,
                ends_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'Potwierdzona',
                notes TEXT DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS inventory (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sku TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL,
                category TEXT NOT NULL,
                warehouse TEXT NOT NULL DEFAULT 'Główny',
                location TEXT DEFAULT '',
                quantity REAL NOT NULL DEFAULT 0,
                reserved REAL NOT NULL DEFAULT 0,
                min_quantity REAL NOT NULL DEFAULT 0,
                purchase_price REAL NOT NULL DEFAULT 0,
                sale_price REAL NOT NULL DEFAULT 0,
                barcode TEXT DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS tires (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                client_id INTEGER NOT NULL REFERENCES clients(id),
                vehicle_id INTEGER NOT NULL REFERENCES vehicles(id),
                season TEXT NOT NULL,
                size TEXT NOT NULL,
                brand TEXT DEFAULT '',
                tread_front REAL DEFAULT 0,
                tread_rear REAL DEFAULT 0,
                location TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'W magazynie',
                stored_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS invoices (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                number TEXT NOT NULL UNIQUE,
                client_id INTEGER NOT NULL REFERENCES clients(id),
                order_id INTEGER REFERENCES orders(id),
                kind TEXT NOT NULL DEFAULT 'FV',
                issued_at TEXT NOT NULL,
                due_at TEXT NOT NULL,
                net REAL NOT NULL,
                vat REAL NOT NULL DEFAULT 23,
                status TEXT NOT NULL DEFAULT 'Do zapłaty',
                currency TEXT NOT NULL DEFAULT 'PLN'
            );
            CREATE TABLE IF NOT EXISTS purchases (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                number TEXT NOT NULL,
                supplier TEXT NOT NULL,
                supplier_nip TEXT DEFAULT '',
                issued_at TEXT NOT NULL,
                due_at TEXT,
                net REAL NOT NULL,
                vat REAL NOT NULL DEFAULT 23,
                currency TEXT NOT NULL DEFAULT 'PLN',
                notes TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'Zaksięgowana',
                source_type TEXT DEFAULT '',
                source_hash TEXT DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS purchase_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                purchase_id INTEGER NOT NULL REFERENCES purchases(id) ON DELETE CASCADE,
                sku TEXT NOT NULL,
                name TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT 'Inne',
                quantity REAL NOT NULL,
                unit_price REAL NOT NULL,
                sale_price REAL NOT NULL DEFAULT 0,
                supplier_sku TEXT DEFAULT '',
                manufacturer_sku TEXT DEFAULT '',
                barcode TEXT DEFAULT '',
                source_wz TEXT DEFAULT '',
                stock_item INTEGER NOT NULL DEFAULT 1,
                position INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS purchase_item_allocations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                purchase_item_id INTEGER NOT NULL REFERENCES purchase_items(id) ON DELETE CASCADE,
                order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
                order_item_id INTEGER REFERENCES order_items(id) ON DELETE SET NULL,
                quantity REAL NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                client_id INTEGER NOT NULL REFERENCES clients(id),
                phone TEXT NOT NULL,
                body TEXT NOT NULL,
                kind TEXT NOT NULL DEFAULT 'Serwis',
                status TEXT NOT NULL DEFAULT 'Wysłano',
                sent_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS notification_settings (
                id INTEGER PRIMARY KEY CHECK(id=1),
                enabled INTEGER NOT NULL DEFAULT 0,
                telegram_target TEXT NOT NULL DEFAULT 'telegram',
                due_soon_hours REAL NOT NULL DEFAULT 4,
                diagnostic_stale_hours REAL NOT NULL DEFAULT 4,
                parts_stale_hours REAL NOT NULL DEFAULT 24,
                general_stale_hours REAL NOT NULL DEFAULT 8,
                ready_pickup_hours REAL NOT NULL DEFAULT 4,
                cooldown_hours REAL NOT NULL DEFAULT 12,
                quiet_start TEXT NOT NULL DEFAULT '19:00',
                quiet_end TEXT NOT NULL DEFAULT '07:00',
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS notification_deliveries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                notification_key TEXT NOT NULL UNIQUE,
                order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
                rule_key TEXT NOT NULL,
                fingerprint TEXT NOT NULL DEFAULT '',
                target TEXT NOT NULL,
                sent_at TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS notification_deliveries_order_rule
                ON notification_deliveries(order_id,rule_key,sent_at);
            CREATE TABLE IF NOT EXISTS audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                at TEXT NOT NULL,
                user_id INTEGER,
                username TEXT NOT NULL DEFAULT '',
                action TEXT NOT NULL,
                entity_type TEXT NOT NULL DEFAULT '',
                entity_id INTEGER,
                summary TEXT NOT NULL DEFAULT '',
                details TEXT
            );
            CREATE INDEX IF NOT EXISTS audit_log_at ON audit_log(at DESC, id DESC);
            CREATE INDEX IF NOT EXISTS audit_log_entity ON audit_log(entity_type, entity_id);
            -- Indeksy wydajnościowe dla najczęstszych filtrów i złączeń.
            CREATE INDEX IF NOT EXISTS orders_status ON orders(status);
            CREATE INDEX IF NOT EXISTS orders_client ON orders(client_id);
            CREATE INDEX IF NOT EXISTS orders_vehicle ON orders(vehicle_id);
            CREATE INDEX IF NOT EXISTS orders_employee ON orders(employee_id);
            CREATE INDEX IF NOT EXISTS orders_created ON orders(created_at);
            CREATE INDEX IF NOT EXISTS order_items_order ON order_items(order_id);
            CREATE INDEX IF NOT EXISTS appointments_start ON appointments(starts_at);
            CREATE INDEX IF NOT EXISTS appointments_employee ON appointments(employee_id);
            CREATE INDEX IF NOT EXISTS vehicles_client ON vehicles(client_id);
            CREATE INDEX IF NOT EXISTS order_photos_order ON order_photos(order_id);
            CREATE INDEX IF NOT EXISTS purchase_items_purchase ON purchase_items(purchase_id);
            CREATE INDEX IF NOT EXISTS invoices_client ON invoices(client_id);
            CREATE INDEX IF NOT EXISTS tires_location ON tires(location);
            """
        )
        user_table_sql = db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='app_users'").fetchone()[0]
        if "'worker'" not in user_table_sql:
            db.commit()
            db.execute("PRAGMA foreign_keys=OFF")
            db.executescript("""
                DROP TABLE IF EXISTS app_sessions;
                CREATE TABLE app_users_new (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    password_hash TEXT NOT NULL,
                    display_name TEXT NOT NULL,
                    role TEXT NOT NULL CHECK(role IN ('admin','advisor','worker')),
                    employee_id INTEGER REFERENCES employees(id) ON DELETE SET NULL,
                    active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    password_changed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                INSERT INTO app_users_new(id,username,password_hash,display_name,role,employee_id,active,created_at,password_changed_at)
                SELECT id,username,password_hash,display_name,role,employee_id,active,created_at,password_changed_at FROM app_users;
                DROP TABLE app_users;
                ALTER TABLE app_users_new RENAME TO app_users;
                CREATE TABLE app_sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    token_hash TEXT NOT NULL UNIQUE,
                    user_id INTEGER NOT NULL REFERENCES app_users(id) ON DELETE CASCADE,
                    csrf_token TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
            """)
            db.commit()
            db.execute("PRAGMA foreign_keys=ON")
        existing_columns = {row[1] for row in db.execute("PRAGMA table_info(orders)")}
        migrations = {
            "intake_mileage": "INTEGER DEFAULT 0",
            "fuel_level": "TEXT DEFAULT '1/2'",
            "keys_count": "INTEGER DEFAULT 1",
            "documents": "TEXT DEFAULT ''",
            "vehicle_condition": "TEXT DEFAULT ''",
            "customer_request": "TEXT DEFAULT ''",
            "consent_work": "INTEGER DEFAULT 1",
            "consent_test_drive": "INTEGER DEFAULT 1",
            "consent_price_change": "INTEGER DEFAULT 1",
            "consent_pickup": "INTEGER DEFAULT 1",
            "released_at": "TEXT",
            "release_notes": "TEXT DEFAULT ''",
            "closed_at": "TEXT",
            "updated_at": "TEXT",
            "archived": "INTEGER NOT NULL DEFAULT 0",
        }
        for column, definition in migrations.items():
            if column not in existing_columns:
                db.execute(f"ALTER TABLE orders ADD COLUMN {column} {definition}")
        for table in ("clients", "vehicles"):
            cols = {row[1] for row in db.execute(f"PRAGMA table_info({table})")}
            if "archived" not in cols:
                db.execute(f"ALTER TABLE {table} ADD COLUMN archived INTEGER NOT NULL DEFAULT 0")
        db.execute("CREATE INDEX IF NOT EXISTS orders_archived ON orders(archived)")
        db.execute("CREATE INDEX IF NOT EXISTS clients_archived ON clients(archived)")
        db.execute("""UPDATE orders SET closed_at=COALESCE(closed_at,created_at)
                      WHERE status IN ('Zakończone','Anulowane') AND closed_at IS NULL""")
        db.execute("UPDATE orders SET updated_at=COALESCE(updated_at,created_at,CURRENT_TIMESTAMP)")
        db.execute("""INSERT OR IGNORE INTO notification_settings(
            id,enabled,telegram_target,due_soon_hours,diagnostic_stale_hours,parts_stale_hours,
            general_stale_hours,ready_pickup_hours,cooldown_hours,quiet_start,quiet_end
        ) VALUES(1,0,'telegram',4,4,24,8,4,12,'19:00','07:00')""")
        app_user_columns = {row[1] for row in db.execute("PRAGMA table_info(app_users)")}
        if "menu_access" not in app_user_columns:
            db.execute("ALTER TABLE app_users ADD COLUMN menu_access TEXT")
        vehicle_columns = {row[1] for row in db.execute("PRAGMA table_info(vehicles)")}
        if "engine_capacity" not in vehicle_columns:
            db.execute("ALTER TABLE vehicles ADD COLUMN engine_capacity INTEGER")
        employee_columns = {row[1] for row in db.execute("PRAGMA table_info(employees)")}
        if "hourly_rate" not in employee_columns:
            db.execute("ALTER TABLE employees ADD COLUMN hourly_rate REAL NOT NULL DEFAULT 0")
        if "labor_commission" not in employee_columns:
            db.execute("ALTER TABLE employees ADD COLUMN labor_commission REAL NOT NULL DEFAULT 0")
        order_item_columns = {row[1] for row in db.execute("PRAGMA table_info(order_items)")}
        if "purchase_price" not in order_item_columns:
            db.execute("ALTER TABLE order_items ADD COLUMN purchase_price REAL NOT NULL DEFAULT 0")
        if "stock_deducted" not in order_item_columns:
            db.execute("ALTER TABLE order_items ADD COLUMN stock_deducted REAL NOT NULL DEFAULT 0")
        if "purchase_item_id" not in order_item_columns:
            db.execute("ALTER TABLE order_items ADD COLUMN purchase_item_id INTEGER REFERENCES purchase_items(id) ON DELETE SET NULL")
        purchase_columns = {row[1] for row in db.execute("PRAGMA table_info(purchases)")}
        purchase_migrations = {
            "supplier_nip": "TEXT DEFAULT ''",
            "due_at": "TEXT",
            "vat": "REAL NOT NULL DEFAULT 23",
            "currency": "TEXT NOT NULL DEFAULT 'PLN'",
            "notes": "TEXT DEFAULT ''",
            "source_type": "TEXT DEFAULT ''",
            "source_hash": "TEXT DEFAULT ''",
        }
        for column, definition in purchase_migrations.items():
            if column not in purchase_columns:
                db.execute(f"ALTER TABLE purchases ADD COLUMN {column} {definition}")
        purchase_item_columns = {row[1] for row in db.execute("PRAGMA table_info(purchase_items)")}
        purchase_item_migrations = {
            "sale_price": "REAL NOT NULL DEFAULT 0",
            "supplier_sku": "TEXT DEFAULT ''",
            "manufacturer_sku": "TEXT DEFAULT ''",
            "barcode": "TEXT DEFAULT ''",
            "source_wz": "TEXT DEFAULT ''",
            "stock_item": "INTEGER NOT NULL DEFAULT 1",
        }
        for column, definition in purchase_item_migrations.items():
            if column not in purchase_item_columns:
                db.execute(f"ALTER TABLE purchase_items ADD COLUMN {column} {definition}")
        db.execute("CREATE UNIQUE INDEX IF NOT EXISTS purchases_source_hash ON purchases(source_hash) WHERE TRIM(source_hash)<>''")
        db.execute("""UPDATE order_items
                      SET purchase_price=COALESCE((SELECT purchase_price FROM inventory WHERE inventory.sku=order_items.sku),0)
                      WHERE kind='part' AND purchase_price=0 AND TRIM(sku)<>''""")
        PHOTO_DIR.mkdir(parents=True, exist_ok=True)
        purge_expired_order_photos(db)
        if os.environ.get("LOAD_DEMO_DATA") == "1" and db.execute("SELECT COUNT(*) FROM clients").fetchone()[0] == 0:
            seed(db)
        if db.execute("SELECT COUNT(*) FROM order_items").fetchone()[0] == 0:
            seed_order_items(db)
        db.execute("""UPDATE order_items
                      SET purchase_price=COALESCE((SELECT purchase_price FROM inventory WHERE inventory.sku=order_items.sku),0)
                      WHERE kind='part' AND purchase_price=0 AND TRIM(sku)<>''""")
        db.execute("DELETE FROM app_sessions WHERE datetime(expires_at) <= datetime('now')")
        if db.execute("SELECT COUNT(*) FROM app_users").fetchone()[0] == 0:
            initial_password = os.environ.get("INITIAL_ADMIN_PASSWORD") or f"Nova-{secrets.token_urlsafe(9)}"
            db.execute("INSERT INTO app_users(username,password_hash,display_name,role) VALUES(?,?,?,?)", (
                "admin", password_hash(initial_password), "Administrator", ROLE_ADMIN,
            ))
            credential_file = DATA_DIR / "initial-admin.txt"
            credential_file.write_text(f"login: admin\npassword: {initial_password}\n", encoding="utf-8")
            os.chmod(credential_file, 0o600)


def seed(db):
    today = date.today()
    clients = [
        ("Jan Kowalski", "+48 501 234 987", "jan.kowalski@example.pl", "", "", "Karta"),
        ("Marta Nowak", "+48 602 448 120", "m.nowak@example.pl", "Nowak Design", "5219988776", "Przelew 14 dni"),
        ("ALMOT Logistics Sp. z o.o.", "+48 509 880 221", "flota@almot.pl", "ALMOT Logistics", "5252911044", "Przelew 30 dni"),
        ("Piotr Zieliński", "+48 696 220 110", "p.zielinski@example.pl", "", "", "Gotówka"),
        ("Karolina Wiśniewska", "+48 533 771 884", "karolina.w@example.pl", "", "", "Karta"),
    ]
    db.executemany("INSERT INTO clients(name,phone,email,company,nip,preferred_payment) VALUES(?,?,?,?,?,?)", clients)
    vehicles = [
        (1, "WA 8K221", "Volkswagen", "Passat", 2019, "WVWZZZ3CZKE120021", 128400, "Klient prosi o kontakt przed dodatkowymi pracami"),
        (2, "WI 4421M", "Toyota", "Corolla", 2021, "JTDBR32E102045120", 68420, ""),
        (3, "WZ 9108F", "Ford", "Transit", 2020, "WF0XXXTTGXLM20811", 187220, "Auto flotowe 12/24"),
        (3, "WZ 3112K", "Skoda", "Octavia", 2022, "TMBJG7NE8N0145021", 99210, "Auto flotowe 08/24"),
        (4, "WX 73P02", "BMW", "320d", 2018, "WBA8C51070K883010", 156100, ""),
        (5, "WB 2409A", "Kia", "Sportage", 2020, "U5YPH814GLL120801", 74200, ""),
    ]
    db.executemany("INSERT INTO vehicles(client_id,registration,make,model,year,vin,mileage,notes) VALUES(?,?,?,?,?,?,?,?)", vehicles)
    db.executemany("INSERT INTO employees(name,role,color) VALUES(?,?,?)", [
        ("Marek Lewandowski", "Mechanik", "#f36f45"),
        ("Tomasz Wójcik", "Mechanik", "#4c8bf5"),
        ("Anna Kamińska", "Doradca serwisowy", "#7b61ff"),
        ("Kamil Dąbrowski", "Diagnosta", "#24a179"),
    ])
    orders = [
        ("ZL/2026/0611/01", 1, 1, 1, "Wymiana rozrządu", "Komplet rozrządu z pompą wody", "W realizacji", "Wysoki", f"{today}T15:30", 780, 1240),
        ("ZL/2026/0611/02", 2, 2, 2, "Przegląd okresowy", "Olej, filtry, kontrola układu hamulcowego", "Oczekuje na części", "Normalny", f"{today}T16:30", 420, 510),
        ("ZL/2026/0611/03", 3, 3, 4, "Diagnostyka silnika", "Kontrolka check engine, spadek mocy", "Diagnostyka", "Pilny", f"{today}T13:00", 350, 0),
        ("ZL/2026/0610/04", 4, 5, 1, "Hamulce przód", "Tarcze i klocki osi przedniej", "Gotowe do odbioru", "Normalny", f"{today}T12:00", 460, 980),
        ("ZL/2026/0609/05", 5, 6, 2, "Serwis klimatyzacji", "Kontrola szczelności i uzupełnienie czynnika", "Zakończone", "Normalny", f"{today - timedelta(days=1)}T14:00", 390, 120),
    ]
    db.executemany("""INSERT INTO orders(number,client_id,vehicle_id,employee_id,title,description,status,priority,due_at,labor_net,parts_net)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?)""", orders)
    appointments = [
        (1, 1, 1, "Wymiana rozrządu", f"{today}T08:00", f"{today}T12:30", "W serwisie", ""),
        (3, 3, 4, "Diagnostyka silnika", f"{today}T09:00", f"{today}T11:00", "W serwisie", ""),
        (2, 2, 2, "Przegląd okresowy", f"{today}T11:30", f"{today}T14:30", "Potwierdzona", ""),
        (4, 5, 1, "Hamulce przód", f"{today}T13:00", f"{today}T16:00", "Potwierdzona", ""),
        (5, 6, 2, "Wymiana opon", f"{today + timedelta(days=1)}T08:30", f"{today + timedelta(days=1)}T10:00", "Potwierdzona", "Opony w przechowalni"),
    ]
    db.executemany("INSERT INTO appointments(client_id,vehicle_id,employee_id,title,starts_at,ends_at,status,notes) VALUES(?,?,?,?,?,?,?,?)", appointments)
    stock = [
        ("FIL-OLE-041", "Filtr oleju MANN W 712/95", "Filtry", "Główny", "A-02-04", 14, 3, 8, 24.50, 43.90, "5901234000412"),
        ("OLE-5W30-1L", "Olej 5W-30 LongLife 1L", "Oleje", "Główny", "B-01-02", 9, 5, 12, 31.20, 54.90, "5901234001181"),
        ("KLO-TRW-332", "Klocki hamulcowe TRW GDB1332", "Hamulce", "Główny", "C-04-01", 4, 1, 4, 132.00, 219.00, "5901234003327"),
        ("TAR-ZIM-482", "Tarcza hamulcowa Zimmermann 150.3482", "Hamulce", "Główny", "C-05-03", 2, 2, 4, 188.00, 299.00, "5901234004829"),
        ("PLY-HAM-05", "Płyn hamulcowy DOT4 0.5L", "Chemia", "Główny", "B-03-02", 18, 0, 10, 16.80, 31.90, "5901234005505"),
        ("ROZ-INA-871", "Zestaw rozrządu INA 530 0871 30", "Silnik", "Główny", "D-01-01", 1, 1, 2, 689.00, 1049.00, "5901234008711"),
    ]
    db.executemany("""INSERT INTO inventory(sku,name,category,warehouse,location,quantity,reserved,min_quantity,purchase_price,sale_price,barcode)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?)""", stock)
    tires = [
        (1, 1, "Zimowe", "205/55 R16", "Continental", 6.1, 5.8, "R1-A-014", "W magazynie", str(today - timedelta(days=67))),
        (2, 2, "Letnie", "225/45 R17", "Michelin", 5.2, 5.0, "R1-B-022", "W magazynie", str(today - timedelta(days=44))),
        (5, 6, "Zimowe", "235/55 R18", "Nokian", 7.0, 6.8, "R2-C-008", "Przygotowane", str(today - timedelta(days=91))),
        (3, 4, "Letnie", "205/60 R16", "Goodyear", 3.4, 3.1, "R2-A-031", "W magazynie", str(today - timedelta(days=33))),
    ]
    db.executemany("""INSERT INTO tires(client_id,vehicle_id,season,size,brand,tread_front,tread_rear,location,status,stored_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?)""", tires)
    invoices = [
        ("FV/2026/06/118", 4, 4, "FV", str(today), str(today), 1440, 23, "Opłacona", "PLN"),
        ("FV/2026/06/117", 3, None, "FV", str(today - timedelta(days=1)), str(today + timedelta(days=29)), 5280, 23, "Do zapłaty", "PLN"),
        ("PF/2026/06/401", 5, 5, "Paragon", str(today - timedelta(days=1)), str(today - timedelta(days=1)), 510, 23, "Opłacona", "PLN"),
        ("FV/2026/05/991", 2, None, "FV", str(today - timedelta(days=18)), str(today - timedelta(days=4)), 890, 23, "Po terminie", "PLN"),
    ]
    db.executemany("INSERT INTO invoices(number,client_id,order_id,kind,issued_at,due_at,net,vat,status,currency) VALUES(?,?,?,?,?,?,?,?,?,?)", invoices)
    db.executemany("INSERT INTO purchases(number,supplier,issued_at,net,status) VALUES(?,?,?,?,?)", [
        ("FZ/IC/883102", "Inter Cars S.A.", str(today - timedelta(days=1)), 3480.20, "Zaksięgowana"),
        ("FZ/OP/22018", "Opony Polska", str(today - timedelta(days=4)), 6120.00, "Do zapłaty"),
    ])
    db.executemany("INSERT INTO messages(client_id,phone,body,kind,status,sent_at) VALUES(?,?,?,?,?,?)", [
        (4, "+48 696 220 110", "Dzień dobry, Państwa BMW jest gotowe do odbioru. Zapraszamy do 18:00.", "Gotowe do odbioru", "Dostarczono", f"{today} 11:42:00"),
        (2, "+48 602 448 120", "Przypominamy o dzisiejszej wizycie o 11:30. Auto Centrum Nova.", "Przypomnienie", "Dostarczono", f"{today} 08:02:00"),
    ])


def seed_order_items(db):
    examples = {
        "ZL/2026/0611/01": [("service", "Wymiana zestawu rozrządu", "", 1, 780), ("part", "Zestaw rozrządu INA", "ROZ-INA-871", 1, 1049), ("part", "Pompa wody", "POM-HEP-201", 1, 191)],
        "ZL/2026/0611/02": [("service", "Przegląd okresowy", "", 1, 420), ("part", "Olej 5W-30 LongLife 1L", "OLE-5W30-1L", 5, 54.90), ("part", "Komplet filtrów", "FIL-KPL-041", 1, 235.50)],
        "ZL/2026/0611/03": [("service", "Diagnostyka komputerowa", "", 1, 350)],
        "ZL/2026/0610/04": [("service", "Wymiana tarcz i klocków osi przedniej", "", 1, 460), ("part", "Tarcza hamulcowa Zimmermann", "TAR-ZIM-482", 2, 299), ("part", "Klocki hamulcowe TRW", "KLO-TRW-332", 1, 382)],
        "ZL/2026/0609/05": [("service", "Serwis klimatyzacji", "", 1, 390), ("part", "Czynnik klimatyzacji", "KLIMA-R1234", 1, 120)],
    }
    for number, items in examples.items():
        order = db.execute("SELECT id FROM orders WHERE number=?", (number,)).fetchone()
        if not order:
            continue
        db.executemany(
            "INSERT INTO order_items(order_id,kind,name,sku,quantity,unit_price,position) VALUES(?,?,?,?,?,?,?)",
            [(order[0], kind, name, sku, quantity, price, position) for position, (kind, name, sku, quantity, price) in enumerate(items)],
        )


def joined_orders(db, where="", params=(), include_archived=False, limit=None, offset=0):
    conditions = []
    body = where.strip()
    if body.upper().startswith("WHERE"):
        body = body[5:].strip()
        if body:
            conditions.append(f"({body})")
    if not include_archived:
        conditions.append("o.archived=0")
    where_sql = ("WHERE " + " AND ".join(conditions)) if conditions else ""
    query_params = list(params)
    limit_sql = ""
    if limit is not None:
        limit_sql = " LIMIT ? OFFSET ?"
        query_params = [*query_params, int(limit), int(offset)]
    return rows(db, f"""
        SELECT o.*, c.name client_name, c.phone client_phone, c.email client_email,
               c.company client_company, c.nip client_nip,
               v.registration, v.make, v.model, v.year, v.vin, v.mileage vehicle_mileage,
               v.notes vehicle_notes, e.name employee_name, e.color employee_color,
               ROUND(o.labor_net + o.parts_net, 2) net_total
        FROM orders o
        JOIN clients c ON c.id=o.client_id
        JOIN vehicles v ON v.id=o.vehicle_id
        LEFT JOIN employees e ON e.id=o.employee_id
        {where_sql} ORDER BY CASE o.priority WHEN 'Pilny' THEN 0 WHEN 'Wysoki' THEN 1 ELSE 2 END,
                 o.due_at IS NULL, o.due_at, o.id DESC{limit_sql}
    """, query_params)


def save_purchase(db, data):
    number = str(data.get("number") or "").strip()
    supplier = re.sub(r"\s+", " ", str(data.get("supplier") or "").strip())
    issued_at = str(data.get("issued_at") or local_today())[:10]
    due_at = str(data.get("due_at") or issued_at)[:10]
    date.fromisoformat(issued_at)
    date.fromisoformat(due_at)
    if not number or not supplier:
        raise ValueError("Numer dokumentu i dostawca są wymagane")
    source_hash = str(data.get("source_hash") or "").strip().lower()
    if source_hash and not re.fullmatch(r"[0-9a-f]{64}", source_hash):
        raise ValueError("Nieprawidłowy identyfikator pliku źródłowego")
    duplicate = db.execute("SELECT 1 FROM purchases WHERE number=? AND supplier=? COLLATE NOCASE", (number, supplier)).fetchone()
    if duplicate or (source_hash and db.execute("SELECT 1 FROM purchases WHERE source_hash=?", (source_hash,)).fetchone()):
        raise ValueError("Taki dokument tego dostawcy jest już zapisany")
    vat = float(data.get("vat") or 0)
    if not 0 <= vat <= 100:
        raise ValueError("Nieprawidłowa stawka VAT")
    raw_items = data.get("items")
    if not isinstance(raw_items, list) or not raw_items:
        raise ValueError("Zakup musi zawierać co najmniej jedną pozycję")
    items = []
    for position, item in enumerate(raw_items):
        sku = str(item.get("sku") or "").strip().upper()
        name = re.sub(r"\s+", " ", str(item.get("name") or "").strip())
        category = re.sub(r"\s+", " ", str(item.get("category") or "Inne").strip()) or "Inne"
        quantity = float(item.get("quantity") or 0)
        unit_price = float(item.get("unit_price") or 0)
        sale_price = float(item.get("sale_price") or 0)
        stock_item = 1 if item.get("stock_item", True) in (True, 1, "1", "true", "on") else 0
        allocations = item.get("allocations") or []
        if not sku or not name or quantity <= 0 or unit_price < 0 or sale_price < 0:
            raise ValueError("Każda pozycja zakupu wymaga SKU, nazwy, dodatniej ilości i prawidłowej ceny")
        if not isinstance(allocations, list) or len(allocations) > 20:
            raise ValueError(f"Pozycja {position + 1} ma nieprawidłowy podział na zlecenia")
        prepared_allocations = []
        allocated = 0.0
        for allocation in allocations:
            order_id = int(allocation.get("order_id") or 0)
            allocated_quantity = float(allocation.get("quantity") or 0)
            if not order_id or allocated_quantity <= 0:
                continue
            if abs(allocated_quantity - round(allocated_quantity)) > 1e-9:
                raise ValueError(f"Ilość części „{name}” przydzielona do zlecenia musi być liczbą całkowitą")
            allocated_quantity = float(round(allocated_quantity))
            if not stock_item:
                raise ValueError(f"Pozycji „{name}” nie można dodać do zlecenia jako części")
            order = db.execute("SELECT id,status FROM orders WHERE id=?", (order_id,)).fetchone()
            if not order or order["status"] in ("Zakończone", "Anulowane"):
                raise ValueError(f"Wybrane zlecenie dla pozycji „{name}” nie jest aktywne")
            allocated += allocated_quantity
            prepared_allocations.append((order_id, allocated_quantity))
        if allocated > quantity + 1e-9:
            raise ValueError(f"Rozdzielono więcej sztuk pozycji „{name}” niż zawiera dokument")
        items.append({
            "sku": sku, "name": name, "category": category, "quantity": quantity,
            "unit_price": unit_price, "sale_price": sale_price, "stock_item": stock_item,
            "supplier_sku": str(item.get("supplier_sku") or "").strip(),
            "manufacturer_sku": str(item.get("manufacturer_sku") or "").strip(),
            "barcode": re.sub(r"\D", "", str(item.get("barcode") or "")),
            "source_wz": str(item.get("source_wz") or "").strip(),
            "position": int(item.get("position", position)), "allocations": prepared_allocations,
        })
    net = round(sum(item["quantity"] * item["unit_price"] for item in items), 2)
    cur = db.execute("""INSERT INTO purchases(number,supplier,supplier_nip,issued_at,due_at,net,vat,currency,notes,status,source_type,source_hash)
                      VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""", (
        number, supplier, normalized_nip(data.get("supplier_nip")), issued_at, due_at, net, vat,
        str(data.get("currency") or "PLN"), str(data.get("notes") or "").strip(),
        str(data.get("status") or "Zaksięgowana"), str(data.get("source_type") or ""), source_hash,
    ))
    purchase_id = cur.lastrowid
    affected_orders = set()
    for item in items:
        item_cur = db.execute("""INSERT INTO purchase_items(
            purchase_id,sku,name,category,quantity,unit_price,sale_price,supplier_sku,manufacturer_sku,barcode,source_wz,stock_item,position
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
            purchase_id,item["sku"],item["name"],item["category"],item["quantity"],item["unit_price"],item["sale_price"],
            item["supplier_sku"],item["manufacturer_sku"],item["barcode"],item["source_wz"],item["stock_item"],item["position"],
        ))
        purchase_item_id = item_cur.lastrowid
        if not item["stock_item"]:
            continue
        existing = db.execute("SELECT id,sale_price,barcode FROM inventory WHERE sku=? COLLATE NOCASE", (item["sku"],)).fetchone()
        if existing:
            db.execute("""UPDATE inventory SET quantity=quantity+?,name=?,category=?,purchase_price=?,
                          sale_price=CASE WHEN ?>0 THEN ? ELSE sale_price END,
                          barcode=CASE WHEN TRIM(barcode)='' THEN ? ELSE barcode END WHERE id=?""",
                       (item["quantity"],item["name"],item["category"],item["unit_price"],item["sale_price"],item["sale_price"],item["barcode"],existing["id"]))
        else:
            db.execute("""INSERT INTO inventory(sku,name,category,quantity,purchase_price,sale_price,barcode)
                          VALUES(?,?,?,?,?,?,?)""", (item["sku"],item["name"],item["category"],item["quantity"],item["unit_price"],item["sale_price"],item["barcode"]))
        for order_id, allocated_quantity in item["allocations"]:
            next_position = db.execute("SELECT COALESCE(MAX(position),-1)+1 FROM order_items WHERE order_id=?", (order_id,)).fetchone()[0]
            order_item = db.execute("""INSERT INTO order_items(
                order_id,kind,name,sku,quantity,unit_price,purchase_price,stock_deducted,purchase_item_id,notes,position
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?)""", (
                order_id,"part",item["name"],item["sku"],allocated_quantity,item["sale_price"],item["unit_price"],allocated_quantity,purchase_item_id,
                f"HART · {number}" + (f" · WZ {item['source_wz']}" if item["source_wz"] else ""),next_position,
            ))
            db.execute("UPDATE inventory SET quantity=quantity-? WHERE sku=? COLLATE NOCASE", (allocated_quantity,item["sku"]))
            db.execute("""INSERT INTO purchase_item_allocations(purchase_item_id,order_id,order_item_id,quantity)
                          VALUES(?,?,?,?)""", (purchase_item_id,order_id,order_item.lastrowid,allocated_quantity))
            affected_orders.add(order_id)
    for order_id in affected_orders:
        totals = db.execute("""SELECT
            COALESCE(SUM(CASE WHEN kind='service' THEN quantity*unit_price ELSE 0 END),0),
            COALESCE(SUM(CASE WHEN kind='part' THEN quantity*unit_price ELSE 0 END),0)
            FROM order_items WHERE order_id=?""", (order_id,)).fetchone()
        db.execute("UPDATE orders SET labor_net=?,parts_net=?,updated_at=? WHERE id=?", (totals[0],totals[1],local_now().isoformat(timespec="seconds"),order_id))
    return {"id": purchase_id, "net": net, "allocated_orders": len(affected_orders),
            "message": "XML HART zaimportowany, a części przyjęte i rozdzielone" if data.get("source_type") == "HART_XML" else "Zakup zapisany, a towar przyjęty do magazynu"}


def calendar_events(db, day, employee_id=None, active_orders_only=False):
    appointment_sql = """
        SELECT a.id,a.title,a.starts_at,a.ends_at,a.status,a.notes,a.employee_id,
               c.name client_name,c.phone,v.registration,v.make,v.model,
               e.name employee_name,e.color employee_color,'appointment' source,NULL order_id,'Wizyta' event_kind
        FROM appointments a
        JOIN clients c ON c.id=a.client_id
        JOIN vehicles v ON v.id=a.vehicle_id
        LEFT JOIN employees e ON e.id=a.employee_id
        WHERE substr(a.starts_at,1,10)=?
    """
    appointment_params = [day]
    if employee_id is not None:
        appointment_sql += " AND a.employee_id=?"
        appointment_params.append(employee_id)
    events = rows(db, appointment_sql, appointment_params)

    order_conditions = ["substr(event_at,1,10)=?"]
    order_params = [day]
    if employee_id is not None:
        order_conditions.append("o.employee_id=?")
        order_params.append(employee_id)
    if active_orders_only:
        placeholders = ",".join("?" for _ in ACTIVE_WORKER_STATUSES)
        order_conditions.append(f"o.status IN ({placeholders})")
        order_params.extend(ACTIVE_WORKER_STATUSES)
    order_where = " AND ".join(order_conditions)
    order_base = """
        SELECT event_id id,event_title title,event_at starts_at,event_at ends_at,o.status,'' notes,o.employee_id,
               c.name client_name,c.phone,v.registration,v.make,v.model,
               e.name employee_name,e.color employee_color,'order' source,o.id order_id,'' event_kind
        FROM orders o
        JOIN clients c ON c.id=o.client_id
        JOIN vehicles v ON v.id=o.vehicle_id
        LEFT JOIN employees e ON e.id=o.employee_id
    """
    for event_kind, column, prefix in (
        ("Planowane zakończenie", "due_at", "Planowane zakończenie"),
        ("Wydanie pojazdu", "released_at", "Wydanie pojazdu"),
    ):
        sql = f"""
            WITH order_events AS (
                SELECT 'order-'||id||'-{column}' event_id,
                       '{prefix}: '||number||' · '||title event_title,
                       {column} event_at,id
                FROM orders WHERE {column} IS NOT NULL AND TRIM({column})<>''
            )
            {order_base}
            JOIN order_events oe ON oe.id=o.id
            WHERE {order_where}
        """
        for event in rows(db, sql, order_params):
            event["event_kind"] = event_kind
            events.append(event)
    return sorted(events, key=lambda item: (item.get("starts_at") or "", str(item.get("id"))))


def calendar_events_range(db, start_day, end_day, employee_id=None, active_orders_only=False):
    events = []
    current = start_day
    while current <= end_day:
        events.extend(calendar_events(db, current.isoformat(), employee_id, active_orders_only))
        current += timedelta(days=1)
    return events


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(FRONTEND), **kwargs)

    def log_message(self, fmt, *args):
        print(f"[{datetime.now().strftime('%H:%M:%S')}] {fmt % args}")

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Permissions-Policy", "camera=(self), microphone=(), geolocation=()")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; connect-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'")
        if os.environ.get("COOKIE_SECURE") == "1":
            self.send_header("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        super().end_headers()

    def json_response(self, payload, status=HTTPStatus.OK, extra_headers=None):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for name, value in (extra_headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)

    def commit_response(self, db, payload, status=HTTPStatus.OK, extra_headers=None):
        db.commit()
        return self.json_response(payload, status, extra_headers)

    def cookie_value(self, name):
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get("Cookie", ""))
        except Exception:
            return ""
        return cookie[name].value if name in cookie else ""

    def client_ip(self):
        if os.environ.get("TRUST_PROXY") == "1":
            forwarded = self.headers.get("X-Forwarded-For", "").split(",", 1)[0].strip()
            if forwarded:
                return forwarded
        return self.client_address[0]

    def current_user(self):
        token = self.cookie_value(SESSION_COOKIE)
        if not token:
            return None
        with connection() as db:
            session = db.execute("""SELECT s.csrf_token,s.expires_at,u.id,u.username,u.display_name,u.role,u.employee_id,u.active,u.menu_access
                                    FROM app_sessions s JOIN app_users u ON u.id=s.user_id
                                    WHERE s.token_hash=? AND datetime(s.expires_at)>datetime('now')""", (session_token_hash(token),)).fetchone()
            if not session or not session["active"]:
                return None
            db.execute("UPDATE app_sessions SET last_seen_at=CURRENT_TIMESTAMP WHERE token_hash=?", (session_token_hash(token),))
            return dict(session)

    def require_access(self, path, method):
        user = self.current_user()
        if not user:
            self.json_response({"error": "Wymagane jest zalogowanie", "code": "AUTH_REQUIRED"}, HTTPStatus.UNAUTHORIZED)
            return None
        if method in {"POST", "PATCH", "DELETE"}:
            supplied = self.headers.get("X-CSRF-Token", "")
            if not supplied or not hmac.compare_digest(supplied, user["csrf_token"]):
                self.json_response({"error": "Sesja formularza wygasła. Odśwież stronę.", "code": "CSRF_FAILED"}, HTTPStatus.FORBIDDEN)
                return None
        if user["role"] == ROLE_ADMIN:
            return user
        # Punkty wspólne (działanie aplikacji) — dostępne dla każdego zalogowanego użytkownika.
        if matches_endpoint(SHARED_ENDPOINTS, path, method):
            return user
        # Dostęp do modułu wynika z indywidualnego zestawu menu (preset roli + zmiany administratora).
        module = endpoint_module(path, method)
        menu = set(user_menu_list(user["role"], user.get("menu_access")))
        allowed = bool(module) and module in menu
        # Pracownik w obrębie przyznanego modułu ma odczyt oraz wąski zestaw zapisów (status, zdjęcia).
        if allowed and user["role"] == ROLE_WORKER and method != "GET":
            allowed = matches_endpoint(WORKER_WRITE_ENDPOINTS, path, method)
        if not allowed:
            self.json_response({"error": "Brak uprawnień do tej operacji", "code": "FORBIDDEN"}, HTTPStatus.FORBIDDEN)
            return None
        return user

    def session_cookie(self, token, max_age=SESSION_HOURS * 3600):
        secure = "; Secure" if os.environ.get("COOKIE_SECURE") == "1" else ""
        return f"{SESSION_COOKIE}={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={max_age}{secure}"

    def body(self):
        length = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(length) or b"{}")

    def reject_large_body(self):
        # Odczytujemy treść w kawałkach (stały narzut pamięci) tylko po to, aby klient
        # mógł odebrać odpowiedź 413, po czym zamykamy połączenie. Nie parsujemy JSON-a,
        # więc ogromny payload nie obciąża pamięci ani CPU.
        self.close_connection = True
        try:
            remaining = min(int(self.headers.get("Content-Length", 0) or 0), 64 * 1024 * 1024)
            while remaining > 0:
                chunk = self.rfile.read(min(65536, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
        except OSError:
            pass
        return self.json_response({"error": "Treść żądania jest zbyt duża"}, HTTPStatus.REQUEST_ENTITY_TOO_LARGE)

    def require_hermes_token(self):
        supplied = self.headers.get("Authorization", "")
        expected = f"Bearer {HERMES_INTEGRATION_TOKEN}" if HERMES_INTEGRATION_TOKEN else ""
        if not expected or not hmac.compare_digest(supplied, expected):
            self.json_response({"error": "Nieprawidłowy token integracji", "code": "INTEGRATION_AUTH_FAILED"}, HTTPStatus.UNAUTHORIZED)
            return False
        return True

    def hermes_notifications(self):
        with connection() as db:
            settings = notification_settings(db)
            active_statuses = (*ACTIVE_WORKER_STATUSES, "Gotowe do odbioru")
            placeholders = ",".join("?" for _ in active_statuses)
            orders = joined_orders(db, f"WHERE o.status IN ({placeholders})", active_statuses)
            deliveries = rows(db, """SELECT order_id,rule_key,MAX(sent_at) sent_at
                                      FROM notification_deliveries GROUP BY order_id,rule_key""")
            candidates = notification_candidates(orders, settings, deliveries)
            return self.json_response({
                "enabled": settings["enabled"], "target": settings["telegram_target"],
                "timezone": APP_TIMEZONE, "notifications": candidates,
            })

    def acknowledge_hermes_notifications(self, data):
        delivered = data.get("delivered")
        if not isinstance(delivered, list) or len(delivered) > 100:
            return self.json_response({"error": "Nieprawidłowa lista potwierdzeń"}, HTTPStatus.BAD_REQUEST)
        target = str(data.get("target", ""))[:120]
        sent_at = local_now().isoformat(timespec="seconds")
        with connection() as db:
            for item in delivered:
                if not isinstance(item, dict):
                    continue
                key = str(item.get("key", ""))
                rule_key = str(item.get("rule_key", ""))[:40]
                fingerprint = str(item.get("fingerprint", ""))[:100]
                try:
                    order_id = int(item.get("order_id"))
                except (TypeError, ValueError):
                    continue
                if not re.fullmatch(r"[0-9a-f]{64}", key) or not re.fullmatch(r"[a-z_]{3,40}", rule_key):
                    continue
                db.execute("""INSERT OR IGNORE INTO notification_deliveries(
                    notification_key,order_id,rule_key,fingerprint,target,sent_at
                ) VALUES(?,?,?,?,?,?)""", (key, order_id, rule_key, fingerprint, target, sent_at))
            db.commit()
        return self.json_response({"message": "Potwierdzenia zapisane", "sent_at": sent_at})

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/api/health":
            try:
                with connection() as db:
                    db.execute("SELECT 1").fetchone()
                return self.json_response({"status": "ok", "version": APP_VERSION, "database": "ready", "ocr": OCR_ENGINE})
            except sqlite3.Error:
                return self.json_response({"status": "error", "database": "unavailable"}, HTTPStatus.SERVICE_UNAVAILABLE)
        if parsed.path == "/api/auth/me":
            user = self.current_user()
            if not user:
                return self.json_response({"error": "Wymagane jest zalogowanie", "code": "AUTH_REQUIRED"}, HTTPStatus.UNAUTHORIZED)
            return self.json_response({"user": {**{key: user[key] for key in ("id", "username", "display_name", "role", "employee_id")}, "menu": user_menu_list(user["role"], user.get("menu_access"))}, "csrf_token": user["csrf_token"]})
        if parsed.path == "/api/integrations/hermes/notifications":
            if not self.require_hermes_token():
                return
            return self.hermes_notifications()
        if parsed.path.startswith("/api/order-photos/"):
            if not self.require_access(parsed.path, "GET"):
                return
            return self.serve_order_photo(parsed.path)
        if parsed.path.startswith("/api/"):
            if not self.require_access(parsed.path, "GET"):
                return
            return self.api_get(parsed.path, parse_qs(parsed.query))
        if parsed.path not in ("/", "/index.html") and not (FRONTEND / parsed.path.lstrip("/")).exists():
            self.path = "/index.html"
        return super().do_GET()

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path.startswith("/api/"):
            raw_upload = parsed.path == "/api/scan/document" or bool(re.fullmatch(r"/api/orders/\d+/photos", parsed.path))
            if not raw_upload and int(self.headers.get("Content-Length", 0) or 0) > MAX_JSON_BODY:
                return self.reject_large_body()
            if parsed.path == "/api/auth/login":
                return self.login(self.body())
            if parsed.path == "/api/integrations/hermes/notifications/ack":
                if not self.require_hermes_token():
                    return
                return self.acknowledge_hermes_notifications(self.body())
            if not self.require_access(parsed.path, "POST"):
                return
            if parsed.path == "/api/auth/logout":
                return self.logout()
            if parsed.path == "/api/scan/document":
                return self.scan_document()
            if re.fullmatch(r"/api/orders/\d+/photos", parsed.path):
                return self.upload_order_photo(parsed.path)
            return self.api_post(parsed.path, self.body())
        self.send_error(HTTPStatus.NOT_FOUND)

    def do_DELETE(self):
        parsed = urlparse(self.path)
        if parsed.path.startswith("/api/") and not self.require_access(parsed.path, "DELETE"):
            return
        match = re.fullmatch(r"/api/orders/(\d+)/photos/(\d+)", parsed.path)
        if match:
            return self.delete_order_photo(int(match.group(1)), int(match.group(2)))
        self.send_error(HTTPStatus.NOT_FOUND)

    def login(self, data):
        ip = self.client_ip()
        username = str(data.get("username", "")).strip()
        user_key = f"user:{username.casefold()}"
        ip_key = f"ip:{ip}"
        password = str(data.get("password", ""))
        with connection() as db:
            cutoff = (datetime.now() - timedelta(minutes=15)).isoformat(timespec="seconds")
            db.execute("DELETE FROM login_attempts WHERE attempted_at<?", (cutoff,))
            user_attempts = db.execute("SELECT COUNT(*) FROM login_attempts WHERE identifier=?", (user_key,)).fetchone()[0]
            ip_attempts = db.execute("SELECT COUNT(*) FROM login_attempts WHERE identifier=?", (ip_key,)).fetchone()[0]
            if user_attempts >= 5 or ip_attempts >= 30:
                db.commit()
                return self.json_response({"error": "Zbyt wiele prób logowania. Spróbuj ponownie za 15 minut.", "code": "LOGIN_RATE_LIMIT"}, HTTPStatus.TOO_MANY_REQUESTS)
            user = db.execute("SELECT * FROM app_users WHERE username=? COLLATE NOCASE", (username,)).fetchone()
            valid = bool(user and user["active"] and password_valid(password, user["password_hash"]))
            if not valid:
                attempted_at = datetime.now().isoformat(timespec="seconds")
                db.executemany("INSERT INTO login_attempts(identifier,attempted_at) VALUES(?,?)", ((user_key, attempted_at), (ip_key, attempted_at)))
                db.commit()
                time.sleep(0.15)
                return self.json_response({"error": "Nieprawidłowy login lub hasło", "code": "LOGIN_FAILED"}, HTTPStatus.UNAUTHORIZED)
            db.execute("DELETE FROM login_attempts WHERE identifier IN (?,?)", (user_key, ip_key))
            token = secrets.token_urlsafe(32)
            csrf = secrets.token_urlsafe(24)
            expires_at = (datetime.now() + timedelta(hours=SESSION_HOURS)).isoformat(timespec="seconds")
            db.execute("DELETE FROM app_sessions WHERE user_id=? OR datetime(expires_at)<=datetime('now')", (user["id"],))
            db.execute("INSERT INTO app_sessions(token_hash,user_id,csrf_token,expires_at) VALUES(?,?,?,?)", (session_token_hash(token), user["id"], csrf, expires_at))
            payload = {"user": {**{key: user[key] for key in ("id", "username", "display_name", "role", "employee_id")}, "menu": user_menu_list(user["role"], user["menu_access"])}, "csrf_token": csrf}
            return self.commit_response(db, payload, extra_headers={"Set-Cookie": self.session_cookie(token)})

    def logout(self):
        token = self.cookie_value(SESSION_COOKIE)
        if token:
            with connection() as db:
                db.execute("DELETE FROM app_sessions WHERE token_hash=?", (session_token_hash(token),))
                db.commit()
        return self.json_response({"message": "Wylogowano"}, extra_headers={"Set-Cookie": self.session_cookie("", 0)})

    def serve_order_photo(self, path):
        match = re.fullmatch(r"/api/order-photos/(\d+)", path)
        if not match:
            return self.json_response({"error": "Nie znaleziono zdjęcia"}, 404)
        with connection() as db:
            purge_expired_order_photos(db)
            user = self.current_user()
            sql = """SELECT p.stored_name,p.content_type,p.size FROM order_photos p
                     JOIN orders o ON o.id=p.order_id WHERE p.id=?"""
            params = [int(match.group(1))]
            if user["role"] == ROLE_WORKER:
                sql += f" AND {worker_order_filter('o')}"
                params.extend(worker_order_params(user))
            photo = db.execute(sql, params).fetchone()
            if not photo:
                return self.json_response({"error": "Zdjęcie wygasło lub zostało usunięte"}, 404)
            file_path = PHOTO_DIR / Path(photo["stored_name"]).name
            if not file_path.is_file():
                return self.json_response({"error": "Brak pliku zdjęcia"}, 404)
            data = file_path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", photo["content_type"])
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "private, max-age=3600")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def upload_order_photo(self, path):
        order_id = int(path.split("/")[3])
        length = int(self.headers.get("Content-Length", 0))
        content_type = self.headers.get("Content-Type", "").split(";", 1)[0].lower()
        suffixes = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/heic": ".heic", "image/heif": ".heif"}
        if length <= 0 or length > MAX_PHOTO_SIZE:
            return self.json_response({"error": "Zdjęcie jest puste lub większe niż 15 MB"}, 400)
        if content_type not in suffixes:
            return self.json_response({"error": "Dozwolone są zdjęcia JPEG, PNG, WebP oraz HEIC"}, 400)
        image_data = self.rfile.read(length)
        if not valid_image_bytes(image_data, content_type):
            return self.json_response({"error": "Plik nie jest prawidłowym zdjęciem"}, 400)
        with connection() as db:
            purge_expired_order_photos(db)
            user = self.current_user()
            sql = "SELECT id,vehicle_id FROM orders o WHERE id=?"
            params = [order_id]
            if user["role"] == ROLE_WORKER:
                sql += f" AND {worker_order_filter('o')}"
                params.extend(worker_order_params(user))
            order = db.execute(sql, params).fetchone()
            if not order:
                return self.json_response({"error": "Nie znaleziono zlecenia"}, 404)
            count = db.execute("SELECT COUNT(*) FROM order_photos WHERE order_id=?", (order_id,)).fetchone()[0]
            if count >= MAX_ORDER_PHOTOS:
                return self.json_response({"error": "Do jednego zlecenia można dodać maksymalnie 10 zdjęć"}, HTTPStatus.CONFLICT)
            stored_name = f"{uuid.uuid4().hex}{suffixes[content_type]}"
            original_name = Path(unquote(self.headers.get("X-File-Name", "zdjecie"))).name[:180] or "zdjecie"
            file_path = PHOTO_DIR / stored_name
            try:
                file_path.write_bytes(image_data)
                cursor = db.execute("""INSERT INTO order_photos(order_id,vehicle_id,original_name,stored_name,content_type,size)
                                     VALUES(?,?,?,?,?,?)""", (order_id, order["vehicle_id"], original_name, stored_name, content_type, length))
            except sqlite3.IntegrityError as exc:
                file_path.unlink(missing_ok=True)
                if "PHOTO_LIMIT" in str(exc):
                    return self.json_response({"error": "Do jednego zlecenia można dodać maksymalnie 10 zdjęć"}, HTTPStatus.CONFLICT)
                raise
            except Exception:
                file_path.unlink(missing_ok=True)
                raise
            photo = db.execute("SELECT id,order_id,vehicle_id,original_name,content_type,size,created_at FROM order_photos WHERE id=?", (cursor.lastrowid,)).fetchone()
            result = dict(photo)
            result["url"] = f"/api/order-photos/{photo['id']}"
            return self.commit_response(db, {"photo": result, "message": f"Dodano zdjęcie {count + 1}/10"}, 201)

    def delete_order_photo(self, order_id, photo_id):
        with connection() as db:
            user = self.current_user()
            sql = """SELECT p.stored_name FROM order_photos p JOIN orders o ON o.id=p.order_id
                     WHERE p.id=? AND p.order_id=?"""
            params = [photo_id, order_id]
            if user["role"] == ROLE_WORKER:
                sql += f" AND {worker_order_filter('o')}"
                params.extend(worker_order_params(user))
            photo = db.execute(sql, params).fetchone()
            if not photo:
                return self.json_response({"error": "Nie znaleziono zdjęcia"}, 404)
            db.execute("DELETE FROM order_photos WHERE id=?", (photo_id,))
            try:
                (PHOTO_DIR / Path(photo["stored_name"]).name).unlink(missing_ok=True)
            except OSError:
                pass
            return self.commit_response(db, {"message": "Zdjęcie zostało usunięte"})

    def scan_document(self):
        length = int(self.headers.get("Content-Length", 0))
        if length <= 0 or length > 20 * 1024 * 1024:
            return self.json_response({"error": "Zdjęcie jest puste lub większe niż 20 MB"}, 400)
        content_type = self.headers.get("Content-Type", "image/jpeg").split(";", 1)[0].lower()
        if content_type not in {"image/jpeg", "image/png", "image/webp", "image/heic", "image/heif"}:
            return self.json_response({"error": "Dozwolone są zdjęcia JPEG, PNG, WebP oraz HEIC"}, 400)
        suffix = {"image/heic": ".heic", "image/heif": ".heic", "image/png": ".png", "image/webp": ".webp"}.get(content_type, ".jpg")
        temp_path = None
        try:
            image_data = self.rfile.read(length)
            if not valid_image_bytes(image_data, content_type):
                return self.json_response({"error": "Plik nie jest prawidłowym zdjęciem"}, 400)
            with tempfile.NamedTemporaryFile(dir=DATA_DIR, suffix=suffix, delete=False) as image_file:
                image_file.write(image_data)
                temp_path = image_file.name
            parsed = parse_registration_document(recognize_document_blocks(temp_path))
            parsed["message"] = "Dokument rozpoznany. Sprawdź dane przed zapisaniem."
            return self.json_response(parsed)
        except (RuntimeError, subprocess.TimeoutExpired, json.JSONDecodeError) as exc:
            return self.json_response({"error": f"Rozpoznawanie nie powiodło się: {exc}"}, 422)
        finally:
            if temp_path:
                try:
                    os.unlink(temp_path)
                except OSError:
                    pass

    def do_PATCH(self):
        parsed = urlparse(self.path)
        if parsed.path.startswith("/api/"):
            if int(self.headers.get("Content-Length", 0) or 0) > MAX_JSON_BODY:
                return self.reject_large_body()
            if not self.require_access(parsed.path, "PATCH"):
                return
            return self.api_patch(parsed.path, self.body())
        self.send_error(HTTPStatus.NOT_FOUND)

    def api_get(self, path, query):
        with connection() as db:
            user = self.current_user()
            if path == "/api/admin/reports":
                today = local_today()
                default_from = today.replace(day=1)
                try:
                    date_from = date.fromisoformat(query.get("from", [str(default_from)])[0])
                    date_to = date.fromisoformat(query.get("to", [str(today)])[0])
                except ValueError:
                    return self.json_response({"error": "Nieprawidłowy zakres dat"}, 400)
                if date_from > date_to:
                    return self.json_response({"error": "Data początkowa nie może być późniejsza niż końcowa"}, 400)
                if (date_to - date_from).days > 1095:
                    return self.json_response({"error": "Jednorazowy raport może obejmować maksymalnie 3 lata"}, 400)
                employee_raw = query.get("employee_id", [""])[0]
                try:
                    employee_id = int(employee_raw) if employee_raw else None
                except ValueError:
                    return self.json_response({"error": "Nieprawidłowy pracownik"}, 400)
                clauses = ["substr(o.created_at,1,10) BETWEEN ? AND ?"]
                params = [str(date_from), str(date_to)]
                if employee_id:
                    clauses.append("o.employee_id=?")
                    params.append(employee_id)
                where = " AND ".join(clauses)
                report_orders = rows(db, f"""
                    SELECT o.id,o.number,substr(o.created_at,1,10) created_date,o.status,o.title,
                           c.name client_name,v.registration,COALESCE(e.name,'Nieprzypisany') employee_name,
                           ROUND(COALESCE(SUM(CASE WHEN oi.kind='service' THEN oi.quantity ELSE 0 END),0),2) labor_units,
                           ROUND(COALESCE(SUM(CASE WHEN oi.kind='service' THEN oi.quantity*oi.unit_price ELSE 0 END),0),2) labor_revenue,
                           ROUND(COALESCE(SUM(CASE WHEN oi.kind='part' THEN oi.quantity*oi.purchase_price ELSE 0 END),0),2) parts_cost,
                           ROUND(COALESCE(SUM(CASE WHEN oi.kind='part' THEN oi.quantity*oi.unit_price ELSE 0 END),0),2) parts_revenue,
                           ROUND(COALESCE(SUM(oi.quantity*oi.unit_price),0),2) total_revenue,
                           ROUND(COALESCE(SUM(CASE WHEN oi.kind='service' THEN oi.quantity ELSE 0 END),0)*COALESCE(e.hourly_rate,0)
                             + COALESCE(SUM(CASE WHEN oi.kind='service' THEN oi.quantity*oi.unit_price ELSE 0 END),0)*COALESCE(e.labor_commission,0)/100,2) estimated_earnings
                    FROM orders o JOIN clients c ON c.id=o.client_id JOIN vehicles v ON v.id=o.vehicle_id
                    LEFT JOIN employees e ON e.id=o.employee_id LEFT JOIN order_items oi ON oi.order_id=o.id
                    WHERE {where} GROUP BY o.id ORDER BY o.created_at DESC,o.id DESC
                """, params)
                employee_rows = rows(db, f"""
                    SELECT COALESCE(e.id,0) employee_id,COALESCE(e.name,'Nieprzypisany') employee_name,
                           COALESCE(e.role,'Brak przypisania') employee_role,COALESCE(e.hourly_rate,0) hourly_rate,
                           COALESCE(e.labor_commission,0) labor_commission,COUNT(DISTINCT o.id) order_count,
                           ROUND(COALESCE(SUM(CASE WHEN oi.kind='service' THEN oi.quantity ELSE 0 END),0),2) labor_units,
                           ROUND(COALESCE(SUM(CASE WHEN oi.kind='service' THEN oi.quantity*oi.unit_price ELSE 0 END),0),2) labor_revenue,
                           ROUND(COALESCE(SUM(CASE WHEN oi.kind='part' THEN oi.quantity*oi.unit_price ELSE 0 END),0),2) parts_revenue,
                           ROUND(COALESCE(SUM(oi.quantity*oi.unit_price),0),2) total_revenue,
                           ROUND(COALESCE(SUM(CASE WHEN oi.kind='service' THEN oi.quantity ELSE 0 END),0)*COALESCE(e.hourly_rate,0)
                             + COALESCE(SUM(CASE WHEN oi.kind='service' THEN oi.quantity*oi.unit_price ELSE 0 END),0)*COALESCE(e.labor_commission,0)/100,2) estimated_earnings
                    FROM orders o LEFT JOIN employees e ON e.id=o.employee_id LEFT JOIN order_items oi ON oi.order_id=o.id
                    WHERE {where} GROUP BY o.employee_id ORDER BY total_revenue DESC,employee_name
                """, params)
                part_rows = rows(db, f"""
                    SELECT COALESCE(NULLIF(oi.sku,''),'Bez SKU') sku,oi.name,
                           ROUND(SUM(oi.quantity),2) quantity,COUNT(DISTINCT o.id) order_count,
                           ROUND(SUM(oi.quantity*oi.purchase_price),2) purchase_total,
                           ROUND(SUM(oi.quantity*oi.unit_price),2) sales_total,
                           ROUND(SUM(oi.quantity*(oi.unit_price-oi.purchase_price)),2) margin
                    FROM order_items oi JOIN orders o ON o.id=oi.order_id
                    WHERE oi.kind='part' AND {where}
                    GROUP BY COALESCE(NULLIF(oi.sku,''),oi.name),oi.name ORDER BY sales_total DESC,oi.name
                """, params)
                service_rows = rows(db, f"""
                    SELECT oi.name,ROUND(SUM(oi.quantity),2) labor_units,COUNT(DISTINCT o.id) order_count,
                           ROUND(SUM(oi.quantity*oi.unit_price),2) revenue,
                           ROUND(SUM(oi.quantity*oi.unit_price)/NULLIF(SUM(oi.quantity),0),2) average_rate
                    FROM order_items oi JOIN orders o ON o.id=oi.order_id
                    WHERE oi.kind='service' AND {where}
                    GROUP BY oi.name ORDER BY revenue DESC,oi.name
                """, params)
                summary = {
                    "order_count": len(report_orders),
                    "labor_units": round(sum(item["labor_units"] for item in report_orders), 2),
                    "labor_revenue": round(sum(item["labor_revenue"] for item in report_orders), 2),
                    "parts_cost": round(sum(item["parts_cost"] for item in report_orders), 2),
                    "parts_revenue": round(sum(item["parts_revenue"] for item in report_orders), 2),
                    "total_revenue": round(sum(item["total_revenue"] for item in report_orders), 2),
                }
                summary["parts_margin"] = round(summary["parts_revenue"] - summary["parts_cost"], 2)
                summary["employee_earnings"] = round(sum(item["estimated_earnings"] for item in employee_rows), 2)
                summary["gross_margin"] = round(summary["labor_revenue"] + summary["parts_margin"] - summary["employee_earnings"], 2)
                return self.json_response({
                    "period": {"from": str(date_from), "to": str(date_to), "employee_id": employee_id},
                    "summary": summary, "orders": report_orders, "employees": employee_rows,
                    "parts": part_rows, "services": service_rows,
                })
            if path == "/api/admin/users":
                user_rows = rows(db, """
                    SELECT u.id,u.username,u.display_name,u.role,u.employee_id,u.active,u.created_at,u.menu_access,
                           e.name employee_name
                    FROM app_users u LEFT JOIN employees e ON e.id=u.employee_id
                    ORDER BY u.display_name,u.username
                """)
                for item in user_rows:
                    item["menu"] = user_menu_list(item["role"], item.pop("menu_access", None))
                return self.json_response(user_rows)
            if path == "/api/admin/audit":
                try:
                    limit = max(1, min(int(query.get("limit", ["200"])[0]), 1000))
                except ValueError:
                    limit = 200
                entries = rows(db, """SELECT id,at,username,action,entity_type,entity_id,summary
                                       FROM audit_log ORDER BY at DESC,id DESC LIMIT ?""", (limit,))
                return self.json_response(entries)
            if path == "/api/admin/notification-settings":
                settings = notification_settings(db)
                settings["recent_deliveries"] = rows(db, """SELECT nd.sent_at,nd.rule_key,nd.target,o.number,o.title
                    FROM notification_deliveries nd JOIN orders o ON o.id=nd.order_id
                    ORDER BY nd.sent_at DESC,nd.id DESC LIMIT 10""")
                return self.json_response(settings)
            if path == "/api/admin/employees":
                return self.json_response(rows(db, """
                    SELECT e.*,COUNT(DISTINCT u.id) user_count,COUNT(DISTINCT o.id) order_count
                    FROM employees e
                    LEFT JOIN app_users u ON u.employee_id=e.id
                    LEFT JOIN orders o ON o.employee_id=e.id
                    GROUP BY e.id ORDER BY e.name
                """))
            if path == "/api/bootstrap":
                if user["role"] == ROLE_WORKER:
                    active_filter = worker_order_filter("o")
                    active_params = worker_order_params(user)
                    return self.json_response({
                        "employees": rows(db, "SELECT * FROM employees WHERE id=?", (user["employee_id"],)),
                        "clients": rows(db, f"""SELECT DISTINCT c.* FROM clients c JOIN orders o ON o.client_id=c.id
                                                WHERE {active_filter} ORDER BY c.name""", active_params),
                        "vehicles": rows(db, f"""SELECT DISTINCT v.* FROM vehicles v JOIN orders o ON o.vehicle_id=v.id
                                                 WHERE {active_filter} ORDER BY v.registration""", active_params),
                        "today": str(local_today()),
                    })
                return self.json_response({
                    "employees": rows(db, "SELECT * FROM employees ORDER BY name"),
                    "clients": rows(db, "SELECT * FROM clients WHERE archived=0 ORDER BY name"),
                    "vehicles": rows(db, "SELECT * FROM vehicles WHERE archived=0 ORDER BY registration"),
                    "today": str(local_today()),
                })
            if path == "/api/dashboard":
                today = str(local_today())
                active = db.execute("SELECT COUNT(*) FROM orders WHERE status NOT IN ('Zakończone','Anulowane')").fetchone()[0]
                ready = db.execute("SELECT COUNT(*) FROM orders WHERE status='Gotowe do odbioru'").fetchone()[0]
                revenue = db.execute("SELECT COALESCE(SUM(net * (1 + vat/100)),0) FROM invoices WHERE issued_at=?", (today,)).fetchone()[0]
                overdue = db.execute("SELECT COALESCE(SUM(net * (1 + vat/100)),0) FROM invoices WHERE status='Po terminie'").fetchone()[0]
                low = db.execute("SELECT COUNT(*) FROM inventory WHERE quantity <= min_quantity").fetchone()[0]
                appointments = calendar_events(db, today)
                recent = joined_orders(db, "WHERE substr(o.created_at,1,10) >= date('now','-14 day')")[:6]
                statuses = rows(db, "SELECT status label, COUNT(*) value FROM orders GROUP BY status ORDER BY value DESC")
                return self.json_response({"kpis": {"active": active, "ready": ready, "revenue": revenue, "overdue": overdue, "low_stock": low}, "appointments": appointments, "orders": recent, "statuses": statuses})
            if path == "/api/order-count":
                clauses = ["o.archived=0", "o.status NOT IN ('Zakończone','Anulowane')"]
                params = []
                if user["role"] == ROLE_WORKER:
                    clauses.append(worker_order_filter("o"))
                    params.extend(worker_order_params(user))
                unfinished = db.execute(
                    "SELECT COUNT(*) FROM orders o WHERE " + " AND ".join(clauses), params
                ).fetchone()[0]
                return self.json_response({"unfinished": unfinished})
            if path == "/api/orders":
                q = query.get("q", [""])[0].strip()
                status = query.get("status", [""])[0]
                show_archived = query.get("archived", ["0"])[0] == "1"
                clauses, params = [], []
                if q:
                    clauses.append("(o.number LIKE ? OR c.name LIKE ? OR v.registration LIKE ? OR o.title LIKE ?)")
                    params.extend([f"%{q}%"] * 4)
                if status:
                    clauses.append("o.status=?")
                    params.append(status)
                if show_archived:
                    clauses.append("o.archived=1")
                if user["role"] == ROLE_WORKER:
                    clauses.append(worker_order_filter("o"))
                    params.extend(worker_order_params(user))
                where = "WHERE " + " AND ".join(clauses) if clauses else ""
                limit, offset = page_args(query)
                result = joined_orders(db, where, params, include_archived=show_archived, limit=limit, offset=offset)
                if user["role"] == ROLE_WORKER:
                    for item in result:
                        for key in ("labor_net", "parts_net", "net_total"):
                            item.pop(key, None)
                return self.json_response(result)
            if path.startswith("/api/orders/"):
                tail = path.rsplit("/", 1)[1]
                if not tail.isdigit():
                    return self.json_response({"error": "Nie znaleziono zlecenia"}, 404)
                order_id = int(tail)
                purge_expired_order_photos(db)
                clauses = ["o.id=?"]
                params = [order_id]
                if user["role"] == ROLE_WORKER:
                    clauses.append(worker_order_filter("o"))
                    params.extend(worker_order_params(user))
                order_list = joined_orders(db, "WHERE " + " AND ".join(clauses), params, include_archived=True)
                if not order_list:
                    return self.json_response({"error": "Nie znaleziono zlecenia"}, 404)
                order = order_list[0]
                order["items"] = rows(db, "SELECT * FROM order_items WHERE order_id=? ORDER BY position,id", (order_id,))
                order["photos"] = order_photo_rows(db, order_id)
                order["photo_limit"] = MAX_ORDER_PHOTOS
                if user["role"] == ROLE_WORKER:
                    for key in ("labor_net", "parts_net", "net_total", "client_nip"):
                        order.pop(key, None)
                    for item in order["items"]:
                        item.pop("unit_price", None)
                        item.pop("purchase_price", None)
                else:
                    order["history"] = rows(db, """SELECT at,username,action,summary FROM audit_log
                                                    WHERE entity_type='order' AND entity_id=? ORDER BY at,id""", (order_id,))
                return self.json_response(order)
            if path == "/api/clients":
                if user["role"] == ROLE_WORKER:
                    active_filter = worker_order_filter("o")
                    result = rows(db, f"""
                        SELECT c.id,c.name,c.phone,c.email,c.company,COUNT(DISTINCT o.vehicle_id) vehicle_count,
                               COUNT(DISTINCT o.id) order_count,0 lifetime_value
                        FROM clients c JOIN orders o ON o.client_id=c.id
                        WHERE {active_filter} GROUP BY c.id ORDER BY c.name
                    """, worker_order_params(user))
                    return self.json_response(result)
                show_archived = query.get("archived", ["0"])[0] == "1"
                limit, offset = page_args(query)
                result = rows(db, """
                    SELECT c.*,
                           (SELECT COUNT(*) FROM vehicles v WHERE v.client_id=c.id) vehicle_count,
                           (SELECT COUNT(*) FROM orders o WHERE o.client_id=c.id) order_count,
                           COALESCE((
                               SELECT SUM(o.labor_net + o.parts_net)
                               FROM orders o
                               WHERE o.client_id=c.id AND o.status='Zakończone'
                           ),0) lifetime_value
                    FROM clients c WHERE c.archived=? ORDER BY c.name LIMIT ? OFFSET ?
                """, (1 if show_archived else 0, limit, offset))
                return self.json_response(result)
            if path.startswith("/api/clients/"):
                tail = path.rsplit("/", 1)[1]
                if not tail.isdigit():
                    return self.json_response({"error": "Nie znaleziono klienta"}, 404)
                client_id = int(tail)
                if user["role"] == ROLE_WORKER:
                    active_filter = worker_order_filter("o")
                    client = dict(db.execute(f"""SELECT DISTINCT c.id,c.name,c.phone,c.email,c.company
                                                  FROM clients c JOIN orders o ON o.client_id=c.id
                                                  WHERE c.id=? AND {active_filter}""", [client_id, *worker_order_params(user)]).fetchone() or {})
                else:
                    client = dict(db.execute("SELECT * FROM clients WHERE id=?", (client_id,)).fetchone() or {})
                if not client:
                    return self.json_response({"error": "Nie znaleziono klienta"}, 404)
                if user["role"] == ROLE_WORKER:
                    active_filter = worker_order_filter("o")
                    params = [client_id, *worker_order_params(user)]
                    client["vehicles"] = rows(db, f"""SELECT DISTINCT v.* FROM vehicles v JOIN orders o ON o.vehicle_id=v.id
                                                        WHERE v.client_id=? AND {active_filter}""", params)
                    client["orders"] = joined_orders(db, f"WHERE o.client_id=? AND {active_filter}", params)
                    for item in client["orders"]:
                        for key in ("labor_net", "parts_net", "net_total"):
                            item.pop(key, None)
                else:
                    client["vehicles"] = rows(db, "SELECT * FROM vehicles WHERE client_id=?", (client_id,))
                    client["orders"] = joined_orders(db, "WHERE o.client_id=?", (client_id,))
                return self.json_response(client)
            if path == "/api/appointments":
                range_start = query.get("date_from", [""])[0]
                range_end = query.get("date_to", [""])[0]
                employee_id = user["employee_id"] if user["role"] == ROLE_WORKER else None
                if range_start or range_end:
                    try:
                        start_day = date.fromisoformat(range_start)
                        end_day = date.fromisoformat(range_end)
                    except ValueError:
                        return self.json_response({"error": "Nieprawidłowy zakres terminarza"}, 400)
                    if end_day < start_day or (end_day - start_day).days > 62:
                        return self.json_response({"error": "Zakres terminarza może obejmować maksymalnie 63 dni"}, 400)
                    data = calendar_events_range(db, start_day, end_day, employee_id, user["role"] == ROLE_WORKER)
                    return self.json_response(data)
                day = query.get("date", [str(local_today())])[0]
                try:
                    date.fromisoformat(day)
                except ValueError:
                    return self.json_response({"error": "Nieprawidłowa data terminarza"}, 400)
                data = calendar_events(db, day, employee_id, user["role"] == ROLE_WORKER)
                return self.json_response(data)
            if path == "/api/inventory":
                limit, offset = page_args(query)
                if user["role"] == ROLE_WORKER:
                    return self.json_response(rows(db, """SELECT id,sku,name,category,warehouse,location,quantity,min_quantity,
                                                           quantity available,barcode FROM inventory ORDER BY name LIMIT ? OFFSET ?""", (limit, offset)))
                return self.json_response(rows(db, "SELECT *, quantity available, ROUND((sale_price-purchase_price)/NULLIF(purchase_price,0)*100,1) markup FROM inventory ORDER BY name LIMIT ? OFFSET ?", (limit, offset)))
            if path == "/api/tires":
                return self.json_response(rows(db, """
                    SELECT t.*, c.name client_name, c.phone, v.registration, v.make, v.model
                    FROM tires t JOIN clients c ON c.id=t.client_id JOIN vehicles v ON v.id=t.vehicle_id ORDER BY t.location
                """))
            if path == "/api/invoices":
                return self.json_response(rows(db, """
                    SELECT i.*, c.name client_name,c.company client_company,c.nip client_nip,c.phone client_phone,c.email client_email,
                           o.number order_number,ROUND(i.net*(1+i.vat/100),2) gross
                    FROM invoices i JOIN clients c ON c.id=i.client_id LEFT JOIN orders o ON o.id=i.order_id
                    ORDER BY issued_at DESC, i.id DESC
                """))
            if path.startswith("/api/invoices/"):
                tail = path.rsplit("/", 1)[1]
                if not tail.isdigit():
                    return self.json_response({"error": "Nie znaleziono dokumentu"}, 404)
                invoice_id = int(tail)
                result = rows(db, """
                    SELECT i.*,c.name client_name,c.company client_company,c.nip client_nip,c.phone client_phone,c.email client_email,
                           o.number order_number,o.title order_title,ROUND(i.net*(1+i.vat/100),2) gross
                    FROM invoices i JOIN clients c ON c.id=i.client_id LEFT JOIN orders o ON o.id=i.order_id WHERE i.id=?
                """, (invoice_id,))
                return self.json_response(result[0] if result else {"error": "Nie znaleziono dokumentu"}, 200 if result else 404)
            if path == "/api/purchases":
                return self.json_response(rows(db, """SELECT p.*,ROUND(p.net*(1+p.vat/100),2) gross,
                    COALESCE(SUM(pi.quantity),0) item_quantity FROM purchases p
                    LEFT JOIN purchase_items pi ON pi.purchase_id=p.id GROUP BY p.id ORDER BY issued_at DESC,p.id DESC"""))
            if path.startswith("/api/purchases/"):
                tail = path.rsplit("/", 1)[1]
                if not tail.isdigit():
                    return self.json_response({"error": "Nie znaleziono zakupu"}, 404)
                purchase_id = int(tail)
                purchase = db.execute("SELECT *,ROUND(net*(1+vat/100),2) gross FROM purchases WHERE id=?", (purchase_id,)).fetchone()
                if not purchase:
                    return self.json_response({"error": "Nie znaleziono zakupu"}, 404)
                result = dict(purchase)
                result["items"] = rows(db, "SELECT * FROM purchase_items WHERE purchase_id=? ORDER BY position,id", (purchase_id,))
                return self.json_response(result)
            if path == "/api/messages":
                return self.json_response(rows(db, "SELECT m.*, c.name client_name FROM messages m JOIN clients c ON c.id=m.client_id ORDER BY sent_at DESC"))
            if path == "/api/reports":
                sales = rows(db, """
                    SELECT substr(issued_at,1,7) month, ROUND(SUM(net),2) net, ROUND(SUM(net*(1+vat/100)),2) gross
                    FROM invoices GROUP BY month ORDER BY month
                """)
                profitability = rows(db, """
                    SELECT o.number, o.title, c.name client_name,
                           ROUND(o.labor_net + o.parts_net, 2) revenue,
                           ROUND(COALESCE((SELECT SUM(oi.quantity * oi.purchase_price) FROM order_items oi
                                           WHERE oi.order_id = o.id AND oi.kind = 'part'), 0), 2) cost,
                           ROUND((o.labor_net + o.parts_net)
                                 - COALESCE((SELECT SUM(oi.quantity * oi.purchase_price) FROM order_items oi
                                             WHERE oi.order_id = o.id AND oi.kind = 'part'), 0), 2) margin
                    FROM orders o JOIN clients c ON c.id=o.client_id ORDER BY margin DESC LIMIT 8
                """)
                return self.json_response({"sales": sales, "profitability": profitability})
            if path == "/api/search":
                q = query.get("q", [""])[0].strip()
                if len(q) < 2:
                    return self.json_response([])
                like = f"%{q}%"
                results = []
                if user["role"] == ROLE_WORKER:
                    active_filter = worker_order_filter("o")
                    base_params = worker_order_params(user)
                    for item in rows(db, f"""SELECT DISTINCT c.id,c.name title,c.phone subtitle FROM clients c JOIN orders o ON o.client_id=c.id
                                              WHERE {active_filter} AND (c.name LIKE ? OR c.phone LIKE ?) LIMIT 5""", [*base_params, like, like]):
                        results.append({**item, "type": "Klient", "route": "clients"})
                    for item in rows(db, f"""SELECT DISTINCT v.id,v.registration title,v.make||' '||v.model subtitle FROM vehicles v JOIN orders o ON o.vehicle_id=v.id
                                              WHERE {active_filter} AND (v.registration LIKE ? OR v.vin LIKE ?) LIMIT 5""", [*base_params, like, like]):
                        results.append({**item, "type": "Pojazd", "route": "clients"})
                    for item in rows(db, f"""SELECT o.id,o.number title,o.title subtitle FROM orders o
                                              WHERE {active_filter} AND (o.number LIKE ? OR o.title LIKE ?) LIMIT 5""", [*base_params, like, like]):
                        results.append({**item, "type": "Zlecenie", "route": f"orders/{item['id']}"})
                    return self.json_response(results)
                for item in rows(db, "SELECT id, name title, phone subtitle FROM clients WHERE archived=0 AND (name LIKE ? OR phone LIKE ?) LIMIT 5", (like, like)):
                    results.append({**item, "type": "Klient", "route": "clients"})
                for item in rows(db, "SELECT id, registration title, make||' '||model subtitle FROM vehicles WHERE archived=0 AND (registration LIKE ? OR vin LIKE ?) LIMIT 5", (like, like)):
                    results.append({**item, "type": "Pojazd", "route": "clients"})
                for item in rows(db, "SELECT id, number title, title subtitle FROM orders WHERE archived=0 AND (number LIKE ? OR title LIKE ?) LIMIT 5", (like, like)):
                    results.append({**item, "type": "Zlecenie", "route": f"orders/{item['id']}"})
                return self.json_response(results)
        return self.json_response({"error": "Nieznany endpoint"}, 404)

    def api_post(self, path, data):
        with connection() as db:
            actor = self.current_user()
            try:
                if path == "/api/admin/users":
                    username = str(data.get("username", "")).strip().lower()
                    display_name = re.sub(r"\s+", " ", str(data.get("display_name", "")).strip())
                    role = str(data.get("role", "advisor"))
                    password = str(data.get("password", ""))
                    employee_id = int(data["employee_id"]) if data.get("employee_id") else None
                    if not re.fullmatch(r"[a-z0-9._-]{3,40}", username):
                        raise ValueError("Login musi mieć 3–40 znaków: litery, cyfry, kropka, myślnik lub podkreślenie")
                    if not display_name:
                        raise ValueError("Imię i nazwisko jest wymagane")
                    if role not in (ROLE_ADMIN, ROLE_ADVISOR, ROLE_WORKER):
                        raise ValueError("Nieprawidłowy poziom dostępu")
                    if not valid_credential(password, role):
                        raise ValueError(credential_error(role))
                    if employee_id and not db.execute("SELECT 1 FROM employees WHERE id=?", (employee_id,)).fetchone():
                        raise ValueError("Nie znaleziono pracownika")
                    if role == ROLE_WORKER and not employee_id:
                        raise ValueError("Konto pracownika musi być powiązane z kartą pracownika")
                    menu_access = menu_access_from_payload(role, data.get("menu"))
                    cur = db.execute("""INSERT INTO app_users(username,password_hash,display_name,role,employee_id,menu_access)
                                      VALUES(?,?,?,?,?,?)""", (username, password_hash(password), display_name, role, employee_id, menu_access))
                    log_audit(db, actor, "user.create", "user", cur.lastrowid, f"Utworzono konto {username} ({role})")
                    return self.commit_response(db, {"id": cur.lastrowid, "message": "Użytkownik został utworzony"}, 201)
                if path == "/api/admin/employees":
                    name = re.sub(r"\s+", " ", str(data.get("name", "")).strip())
                    job_role = re.sub(r"\s+", " ", str(data.get("role", "")).strip())
                    color = str(data.get("color", "#2563eb")).strip()
                    if not name or not job_role:
                        raise ValueError("Imię i stanowisko są wymagane")
                    if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
                        raise ValueError("Nieprawidłowy kolor")
                    hourly_rate = float(data.get("hourly_rate") or 0)
                    labor_commission = float(data.get("labor_commission") or 0)
                    if hourly_rate < 0 or not 0 <= labor_commission <= 100:
                        raise ValueError("Stawka i premia muszą być prawidłowymi wartościami dodatnimi")
                    cur = db.execute("INSERT INTO employees(name,role,color,hourly_rate,labor_commission) VALUES(?,?,?,?,?)", (name, job_role, color.lower(), hourly_rate, labor_commission))
                    log_audit(db, actor, "employee.create", "employee", cur.lastrowid, f"Dodano pracownika {name}")
                    return self.commit_response(db, {"id": cur.lastrowid, "message": "Pracownik został dodany"}, 201)
                if path == "/api/clients":
                    name = re.sub(r"\s+", " ", str(data["name"]).strip())
                    if not name:
                        raise ValueError("Nazwa klienta jest wymagana")
                    if len(name) > MAX_TEXT_FIELD:
                        raise ValueError("Nazwa klienta jest zbyt długa")
                    nip = normalized_nip(data.get("nip"))
                    company = re.sub(r"\s+", " ", str(data.get("company", "")).strip())[:MAX_TEXT_FIELD]
                    # Imię i nazwa firmy mogą się powtarzać (np. dwóch klientów o tym samym nazwisku),
                    # dlatego są to ostrzeżenia możliwe do pominięcia. NIP, rejestracja i VIN pozostają unikalne.
                    allow_duplicate = data.get("allow_duplicate") in (True, 1, "1", "true", "on")
                    clients = db.execute("SELECT id,name,company,nip FROM clients").fetchall()
                    if not allow_duplicate:
                        same_name = next((item for item in clients if normalized_person_name(item["name"]) == normalized_person_name(name)), None)
                        if same_name:
                            raise DataConflict(
                                f"Klient „{same_name['name']}” już istnieje w bazie.",
                                "DUPLICATE_CLIENT_NAME",
                                {"client_id": same_name["id"], "client_name": same_name["name"]},
                            )
                    if nip:
                        same_nip = next((item for item in clients if normalized_nip(item["nip"]) == nip), None)
                        if same_nip:
                            raise DataConflict(
                                f"NIP {nip} jest już przypisany do klienta „{same_nip['name']}”.",
                                "DUPLICATE_NIP",
                                {"client_id": same_nip["id"], "client_name": same_nip["name"], "nip": nip},
                            )
                    if company and not allow_duplicate:
                        same_company = next((item for item in clients if item["company"] and normalized_company_name(item["company"]) == normalized_company_name(company)), None)
                        if same_company:
                            raise DataConflict(
                                f"Firma „{same_company['company']}” już istnieje jako klient „{same_company['name']}”.",
                                "DUPLICATE_COMPANY",
                                {"client_id": same_company["id"], "client_name": same_company["name"]},
                            )
                    registration = str(data.get("registration", "")).upper().strip()
                    vin = normalized_vin(data.get("vin"))
                    if registration:
                        existing_registration = db.execute("SELECT registration FROM vehicles WHERE registration=?", (registration,)).fetchone()
                        if existing_registration:
                            raise DataConflict(f"Pojazd o numerze {registration} już istnieje w bazie.", "DUPLICATE_REGISTRATION")
                    if vin:
                        vin_rows = db.execute("""SELECT v.id,v.vin,c.id client_id,c.name client_name,v.registration
                                                FROM vehicles v JOIN clients c ON c.id=v.client_id WHERE TRIM(v.vin)<>''""").fetchall()
                        existing_vin = next((item for item in vin_rows if normalized_vin(item["vin"]) == vin), None)
                        if existing_vin:
                            raise DataConflict(
                                f"VIN {vin} jest już przypisany do pojazdu {existing_vin['registration']} klienta „{existing_vin['client_name']}”.",
                                "VIN_OWNER_CONFLICT",
                                dict(existing_vin),
                            )
                    cur = db.execute("INSERT INTO clients(name,phone,email,company,nip,preferred_payment) VALUES(?,?,?,?,?,?)", (
                        name, data.get("phone", ""), data.get("email", ""), company, nip, data.get("preferred_payment", "Karta")
                    ))
                    client_id = cur.lastrowid
                    vehicle_id = None
                    if registration:
                        vehicle = db.execute("INSERT INTO vehicles(client_id,registration,make,model,year,vin,engine_capacity,mileage) VALUES(?,?,?,?,?,?,?,?)", (
                            client_id, registration, data.get("make", "Inny"), data.get("model", ""), data.get("year") or None,
                            vin, int(data.get("engine_capacity") or 0) or None, int(data.get("mileage") or 0)
                        ))
                        vehicle_id = vehicle.lastrowid
                    log_audit(db, actor, "client.create", "client", client_id, f"Dodano klienta {name}")
                    return self.commit_response(db, {"id": client_id, "vehicle_id": vehicle_id, "message": "Klient został dodany"}, 201)
                if path == "/api/vehicles":
                    client_id = int(data["client_id"])
                    if not db.execute("SELECT 1 FROM clients WHERE id=?", (client_id,)).fetchone():
                        raise ValueError("Nie znaleziono klienta")
                    registration = str(data["registration"]).upper().strip()
                    vin = normalized_vin(data.get("vin"))
                    duplicate_registration = db.execute("""SELECT v.id,v.registration,c.id client_id,c.name client_name
                                                           FROM vehicles v JOIN clients c ON c.id=v.client_id WHERE v.registration=?""", (registration,)).fetchone()
                    if duplicate_registration:
                        raise DataConflict(
                            f"Numer rejestracyjny {registration} jest już przypisany do klienta „{duplicate_registration['client_name']}”.",
                            "DUPLICATE_REGISTRATION",
                            dict(duplicate_registration),
                        )
                    if vin:
                        vin_rows = db.execute("""SELECT v.id,v.vin,v.registration,c.id client_id,c.name client_name
                                                FROM vehicles v JOIN clients c ON c.id=v.client_id WHERE TRIM(v.vin)<>''""").fetchall()
                        duplicate_vin = next((item for item in vin_rows if normalized_vin(item["vin"]) == vin), None)
                        if duplicate_vin:
                            owner_text = "tego klienta" if duplicate_vin["client_id"] == client_id else f"innego klienta „{duplicate_vin['client_name']}”"
                            raise DataConflict(
                                f"VIN {vin} już istnieje: pojazd {duplicate_vin['registration']} jest przypisany do {owner_text}.",
                                "VIN_OWNER_CONFLICT",
                                dict(duplicate_vin),
                            )
                    vehicle = db.execute("""INSERT INTO vehicles(client_id,registration,make,model,year,vin,engine_capacity,mileage,notes)
                                            VALUES(?,?,?,?,?,?,?,?,?)""", (
                        client_id, registration, data.get("make", "Inny"), data.get("model", ""), data.get("year") or None,
                        vin, int(data.get("engine_capacity") or 0) or None, int(data.get("mileage") or 0), data.get("notes", "")
                    ))
                    return self.commit_response(db, {"id": vehicle.lastrowid, "message": "Pojazd został dodany"}, 201)
                if path == "/api/orders":
                    title = re.sub(r"\s+", " ", str(data.get("title") or "").strip())
                    if not title:
                        raise ValueError("Zakres prac jest wymagany")
                    if len(title) > MAX_TEXT_FIELD:
                        raise ValueError("Zakres prac jest zbyt długi")
                    created_at = local_now().isoformat(timespec="seconds")
                    local_day = created_at[:10]
                    vehicle = db.execute("SELECT mileage FROM vehicles WHERE id=? AND client_id=?", (data["vehicle_id"], data["client_id"])).fetchone()
                    if not vehicle:
                        raise ValueError("Wybrany pojazd nie należy do klienta")
                    cur = None
                    # Numer zlecenia liczony jest z bieżącego stanu; przy równoległym
                    # utworzeniu dwóch zleceń tego samego dnia ponawiamy próbę z kolejnym numerem.
                    for attempt in range(6):
                        count = db.execute("SELECT COUNT(*) FROM orders WHERE substr(created_at,1,10)=?", (local_day,)).fetchone()[0] + 1
                        number = f"ZL/{date.fromisoformat(local_day).strftime('%Y/%m%d')}/{count:02d}"
                        try:
                            cur = db.execute("""INSERT INTO orders(number,client_id,vehicle_id,employee_id,title,description,status,priority,due_at,labor_net,parts_net,intake_mileage,customer_request,created_at,updated_at)
                                               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
                                number, data["client_id"], data["vehicle_id"], data.get("employee_id") or None, title, data.get("description", ""),
                                data.get("status", "Nowe"), data.get("priority", "Normalny"), data.get("due_at") or None, float(data.get("labor_net") or 0),
                                float(data.get("parts_net") or 0), int(data.get("intake_mileage") or vehicle[0] or 0), data.get("description", ""), created_at, created_at
                            ))
                            break
                        except sqlite3.IntegrityError:
                            if attempt == 5:
                                raise
                    log_audit(db, actor, "order.create", "order", cur.lastrowid, f"Utworzono zlecenie {number}")
                    return self.commit_response(db, {"id": cur.lastrowid, "number": number, "message": "Zlecenie utworzone"}, 201)
                if path == "/api/appointments":
                    cur = db.execute("""INSERT INTO appointments(client_id,vehicle_id,employee_id,title,starts_at,ends_at,status,notes)
                                       VALUES(?,?,?,?,?,?,?,?)""", (
                        data["client_id"], data["vehicle_id"], data.get("employee_id") or None, data["title"], data["starts_at"], data["ends_at"], "Potwierdzona", data.get("notes", "")
                    ))
                    return self.commit_response(db, {"id": cur.lastrowid, "message": "Wizyta została zaplanowana"}, 201)
                if path == "/api/invoices":
                    client_id = int(data["client_id"])
                    if not db.execute("SELECT 1 FROM clients WHERE id=?", (client_id,)).fetchone():
                        raise ValueError("Nie znaleziono klienta")
                    order_id = int(data["order_id"]) if data.get("order_id") else None
                    order = None
                    if order_id:
                        order = db.execute("SELECT client_id,labor_net+parts_net net FROM orders WHERE id=?", (order_id,)).fetchone()
                        if not order or order["client_id"] != client_id:
                            raise ValueError("Wybrane zlecenie nie należy do klienta")
                    issued_at = str(data.get("issued_at") or local_today())[:10]
                    due_at = str(data.get("due_at") or issued_at)[:10]
                    date.fromisoformat(issued_at)
                    date.fromisoformat(due_at)
                    kind = str(data.get("kind") or "FV").strip()
                    if kind not in {"FV", "Paragon", "Pro forma"}:
                        raise ValueError("Nieprawidłowy typ dokumentu")
                    number = str(data.get("number") or "").strip()
                    if not number:
                        count = db.execute("SELECT COUNT(*) FROM invoices WHERE substr(issued_at,1,7)=?", (issued_at[:7],)).fetchone()[0] + 1
                        number = f"{kind.replace(' ', '').upper()}/{issued_at[:4]}/{issued_at[5:7]}/{count:03d}"
                    net = float(data.get("net") if data.get("net") not in (None, "") else (order["net"] if order else 0))
                    vat = float(data.get("vat") or 0)
                    if net < 0 or not 0 <= vat <= 100:
                        raise ValueError("Kwota i VAT muszą być prawidłowe")
                    cur = db.execute("""INSERT INTO invoices(number,client_id,order_id,kind,issued_at,due_at,net,vat,status,currency)
                                      VALUES(?,?,?,?,?,?,?,?,?,?)""", (
                        number,client_id,order_id,kind,issued_at,due_at,net,vat,
                        str(data.get("status") or "Do zapłaty"),str(data.get("currency") or "PLN"),
                    ))
                    log_audit(db, actor, "invoice.create", "invoice", cur.lastrowid, f"Wystawiono dokument {number} ({kind})")
                    return self.commit_response(db, {"id": cur.lastrowid, "number": number, "message": "Dokument sprzedaży został wystawiony"}, 201)
                if path == "/api/purchases/import/preview":
                    parsed = parse_hart_purchase_xml(data.get("xml"))
                    duplicate = db.execute("SELECT id FROM purchases WHERE source_hash=? OR (number=? AND supplier=? COLLATE NOCASE)",
                                           (parsed["source_hash"],parsed["number"],parsed["supplier"])).fetchone()
                    if duplicate:
                        raise ValueError("Ten dokument HART został już zaimportowany")
                    for item in parsed["items"]:
                        stock = db.execute("SELECT sale_price FROM inventory WHERE sku=? COLLATE NOCASE", (item["sku"],)).fetchone()
                        if stock and float(stock["sale_price"]) > 0:
                            item["sale_price"] = float(stock["sale_price"])
                    parsed["orders"] = joined_orders(db, "WHERE o.status NOT IN ('Zakończone','Anulowane')")
                    return self.json_response(parsed)
                if path == "/api/purchases/import/commit":
                    parsed = parse_hart_purchase_xml(data.get("xml"))
                    decisions = data.get("decisions") or []
                    if not isinstance(decisions, list):
                        raise ValueError("Nieprawidłowy podział pozycji")
                    by_position = {int(item.get("position")): item for item in decisions}
                    for item in parsed["items"]:
                        decision = by_position.get(item["position"], {})
                        item["sale_price"] = float(decision.get("sale_price") or item["sale_price"])
                        item["allocations"] = decision.get("allocations") or []
                    parsed["status"] = "Zaksięgowana"
                    parsed["notes"] = f"Import XML HART" + (f" · sprzedaż {parsed['sale_at']}" if parsed["sale_at"] else "")
                    result = save_purchase(db, parsed)
                    log_audit(db, actor, "purchase.import", "purchase", result.get("id"), f"Import XML HART {parsed.get('number','')}, netto {result.get('net')}")
                    return self.commit_response(db, result, 201)
                if path == "/api/purchases":
                    result = save_purchase(db, data)
                    log_audit(db, actor, "purchase.create", "purchase", result.get("id"), f"Zakup {data.get('number','')}, netto {result.get('net')}")
                    return self.commit_response(db, result, 201)
                if path == "/api/messages":
                    cur = db.execute("INSERT INTO messages(client_id,phone,body,kind,status,sent_at) VALUES(?,?,?,?,?,?)", (
                        data["client_id"], data["phone"], data["body"], data.get("kind", "Serwis"), "Dostarczono", local_now().isoformat(timespec="seconds")
                    ))
                    return self.commit_response(db, {"id": cur.lastrowid, "message": "Wiadomość wysłana"}, 201)
                if path == "/api/inventory":
                    sku = str(data.get("sku", "")).strip().upper()
                    name = re.sub(r"\s+", " ", str(data.get("name", "")).strip())
                    category = re.sub(r"\s+", " ", str(data.get("category", "")).strip())
                    if not sku or not name or not category:
                        raise ValueError("Kod, nazwa i kategoria są wymagane")
                    values = {
                        key: float(data.get(key) or 0)
                        for key in ("quantity", "reserved", "min_quantity", "purchase_price", "sale_price")
                    }
                    if any(value < 0 for value in values.values()):
                        raise ValueError("Wartości magazynowe nie mogą być ujemne")
                    cur = db.execute("""INSERT INTO inventory(
                        sku,name,category,warehouse,location,quantity,reserved,min_quantity,purchase_price,sale_price,barcode
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?)""", (
                        sku, name, category, str(data.get("warehouse", "Główny")).strip() or "Główny",
                        str(data.get("location", "")).strip(), values["quantity"], values["reserved"],
                        values["min_quantity"], values["purchase_price"], values["sale_price"],
                        str(data.get("barcode", "")).strip(),
                    ))
                    log_audit(db, actor, "inventory.create", "inventory", cur.lastrowid, f"Dodano pozycję magazynową {sku}")
                    return self.commit_response(db, {"id": cur.lastrowid, "message": "Pozycja magazynowa została dodana"}, 201)
            except DataConflict as exc:
                db.rollback()
                return self.json_response({"error": str(exc), "code": exc.code, "details": exc.details}, HTTPStatus.CONFLICT)
            except (KeyError, ValueError, sqlite3.IntegrityError) as exc:
                db.rollback()
                return self.json_response({"error": f"Nie udało się zapisać: {exc}"}, 400)
        return self.json_response({"error": "Nieznany endpoint"}, 404)

    def api_patch(self, path, data):
        with connection() as db:
            try:
                user = self.current_user()
                if path == "/api/admin/notification-settings":
                    enabled = 1 if data.get("enabled") in (True, 1, "1", "true", "on") else 0
                    target = str(data.get("telegram_target", "telegram")).strip()
                    if not re.fullmatch(r"telegram(?::[-0-9]+(?::[0-9]+)?)?", target):
                        raise ValueError("Cel Telegram musi mieć format telegram albo telegram:-1001234567890")
                    values = {}
                    limits = {
                        "due_soon_hours": (0.25, 168), "diagnostic_stale_hours": (0.25, 720),
                        "parts_stale_hours": (0.25, 2160), "general_stale_hours": (0.25, 720),
                        "ready_pickup_hours": (0.25, 720), "cooldown_hours": (0.25, 720),
                    }
                    for key, (minimum, maximum) in limits.items():
                        value = float(data.get(key, NOTIFICATION_DEFAULTS[key]))
                        if not minimum <= value <= maximum:
                            raise ValueError(f"Nieprawidłowa wartość pola {key}")
                        values[key] = value
                    quiet_start = str(data.get("quiet_start", "19:00"))
                    quiet_end = str(data.get("quiet_end", "07:00"))
                    for value in (quiet_start, quiet_end):
                        datetime.strptime(value, "%H:%M")
                    db.execute("""UPDATE notification_settings SET enabled=?,telegram_target=?,due_soon_hours=?,
                        diagnostic_stale_hours=?,parts_stale_hours=?,general_stale_hours=?,ready_pickup_hours=?,
                        cooldown_hours=?,quiet_start=?,quiet_end=?,updated_at=? WHERE id=1""", (
                        enabled,target,values["due_soon_hours"],values["diagnostic_stale_hours"],
                        values["parts_stale_hours"],values["general_stale_hours"],values["ready_pickup_hours"],
                        values["cooldown_hours"],quiet_start,quiet_end,local_now().isoformat(timespec="seconds"),
                    ))
                    return self.commit_response(db, {"message": "Ustawienia powiadomień Hermes zapisane"})
                if path.startswith("/api/admin/users/"):
                    user_id = int(path.rsplit("/", 1)[1])
                    current = db.execute("SELECT * FROM app_users WHERE id=?", (user_id,)).fetchone()
                    if not current:
                        raise ValueError("Nie znaleziono użytkownika")
                    updates = {}
                    if "display_name" in data:
                        updates["display_name"] = re.sub(r"\s+", " ", str(data["display_name"]).strip())
                        if not updates["display_name"]:
                            raise ValueError("Imię i nazwisko jest wymagane")
                    if "role" in data:
                        if data["role"] not in (ROLE_ADMIN, ROLE_ADVISOR, ROLE_WORKER):
                            raise ValueError("Nieprawidłowy poziom dostępu")
                        updates["role"] = data["role"]
                    if "active" in data:
                        updates["active"] = 1 if data["active"] in (True, 1, "1", "true", "on") else 0
                    if "employee_id" in data:
                        employee_id = int(data["employee_id"]) if data["employee_id"] else None
                        if employee_id and not db.execute("SELECT 1 FROM employees WHERE id=?", (employee_id,)).fetchone():
                            raise ValueError("Nie znaleziono pracownika")
                        updates["employee_id"] = employee_id
                    new_role = updates.get("role", current["role"])
                    new_active = updates.get("active", current["active"])
                    final_employee_id = updates.get("employee_id", current["employee_id"])
                    if new_role == ROLE_WORKER and not final_employee_id:
                        raise ValueError("Konto pracownika musi być powiązane z kartą pracownika")
                    if "role" in updates and updates["role"] != current["role"] and not data.get("password"):
                        raise ValueError("Przy zmianie poziomu dostępu ustaw nowe hasło lub PIN")
                    if current["role"] == ROLE_ADMIN and (new_role != ROLE_ADMIN or not new_active):
                        active_admins = db.execute("SELECT COUNT(*) FROM app_users WHERE role=? AND active=1", (ROLE_ADMIN,)).fetchone()[0]
                        if active_admins <= 1:
                            raise ValueError("Nie można wyłączyć ani zmienić roli ostatniego administratora")
                    # Aktualizacja dostępu do menu (modułów).
                    if new_role == ROLE_ADMIN:
                        if current["role"] != ROLE_ADMIN:
                            updates["menu_access"] = None
                    elif "menu" in data:
                        updates["menu_access"] = menu_access_from_payload(new_role, data.get("menu"))
                    elif "role" in updates and updates["role"] != current["role"]:
                        updates["menu_access"] = menu_access_from_payload(new_role, None)
                    if data.get("password"):
                        password = str(data["password"])
                        if not valid_credential(password, new_role):
                            raise ValueError(credential_error(new_role))
                        updates["password_hash"] = password_hash(password)
                        updates["password_changed_at"] = datetime.now().isoformat(timespec="seconds")
                    if not updates:
                        raise ValueError("Brak danych do aktualizacji")
                    db.execute(f"UPDATE app_users SET {', '.join(f'{key}=?' for key in updates)} WHERE id=?", [*updates.values(), user_id])
                    if "password_hash" in updates or not new_active:
                        db.execute("DELETE FROM app_sessions WHERE user_id=?", (user_id,))
                    changed = []
                    if "role" in updates and updates["role"] != current["role"]:
                        changed.append(f"rola {current['role']}→{updates['role']}")
                    if "active" in updates:
                        changed.append("konto aktywne" if updates["active"] else "konto zablokowane")
                    if "menu_access" in updates:
                        changed.append("dostęp do menu")
                    if "password_hash" in updates:
                        changed.append("reset hasła/PIN")
                    if "display_name" in updates:
                        changed.append("nazwa")
                    if "employee_id" in updates:
                        changed.append("powiązanie z pracownikiem")
                    log_audit(db, user, "user.update", "user", user_id, f"{current['username']}: " + ("; ".join(changed) or "aktualizacja"))
                    return self.commit_response(db, {"message": "Użytkownik został zaktualizowany"})
                if path.startswith("/api/clients/"):
                    tail = path.rsplit("/", 1)[1]
                    if not tail.isdigit():
                        raise ValueError("Nie znaleziono klienta")
                    client_id = int(tail)
                    row = db.execute("SELECT id,name,archived FROM clients WHERE id=?", (client_id,)).fetchone()
                    if not row:
                        raise ValueError("Nie znaleziono klienta")
                    if "archived" not in data:
                        raise ValueError("Brak danych do aktualizacji")
                    archived = 1 if data["archived"] in (True, 1, "1", "true", "on") else 0
                    db.execute("UPDATE clients SET archived=? WHERE id=?", (archived, client_id))
                    log_audit(db, user, "client.archive" if archived else "client.restore", "client", client_id,
                              ("Zarchiwizowano" if archived else "Przywrócono") + f" klienta {row['name']}")
                    return self.commit_response(db, {"message": "Klient zarchiwizowany" if archived else "Klient przywrócony"})
                if path.startswith("/api/vehicles/"):
                    tail = path.rsplit("/", 1)[1]
                    if not tail.isdigit():
                        raise ValueError("Nie znaleziono pojazdu")
                    vehicle_id = int(tail)
                    row = db.execute("SELECT id,registration,archived FROM vehicles WHERE id=?", (vehicle_id,)).fetchone()
                    if not row:
                        raise ValueError("Nie znaleziono pojazdu")
                    if "archived" not in data:
                        raise ValueError("Brak danych do aktualizacji")
                    archived = 1 if data["archived"] in (True, 1, "1", "true", "on") else 0
                    db.execute("UPDATE vehicles SET archived=? WHERE id=?", (archived, vehicle_id))
                    log_audit(db, user, "vehicle.archive" if archived else "vehicle.restore", "vehicle", vehicle_id,
                              ("Zarchiwizowano" if archived else "Przywrócono") + f" pojazd {row['registration']}")
                    return self.commit_response(db, {"message": "Pojazd zarchiwizowany" if archived else "Pojazd przywrócony"})
                if path.startswith("/api/admin/employees/"):
                    employee_id = int(path.rsplit("/", 1)[1])
                    if not db.execute("SELECT 1 FROM employees WHERE id=?", (employee_id,)).fetchone():
                        raise ValueError("Nie znaleziono pracownika")
                    updates = {}
                    for key in ("name", "role"):
                        if key in data:
                            value = re.sub(r"\s+", " ", str(data[key]).strip())
                            if not value:
                                raise ValueError("Imię i stanowisko są wymagane")
                            updates[key] = value
                    if "color" in data:
                        color = str(data["color"]).strip()
                        if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
                            raise ValueError("Nieprawidłowy kolor")
                        updates["color"] = color.lower()
                    for key in ("hourly_rate", "labor_commission"):
                        if key in data:
                            value = float(data[key] or 0)
                            if value < 0 or (key == "labor_commission" and value > 100):
                                raise ValueError("Stawka i premia muszą być prawidłowymi wartościami dodatnimi")
                            updates[key] = value
                    if not updates:
                        raise ValueError("Brak danych do aktualizacji")
                    db.execute(f"UPDATE employees SET {', '.join(f'{key}=?' for key in updates)} WHERE id=?", [*updates.values(), employee_id])
                    log_audit(db, user, "employee.update", "employee", employee_id, "; ".join(updates.keys()) or "aktualizacja")
                    return self.commit_response(db, {"message": "Pracownik został zaktualizowany"})
                if path.startswith("/api/orders/"):
                    order_id = int(path.rsplit("/", 1)[1])
                    order_sql = "SELECT status,closed_at,employee_id FROM orders o WHERE id=?"
                    order_params = [order_id]
                    if user["role"] == ROLE_WORKER:
                        order_sql += f" AND {worker_order_filter('o')}"
                        order_params.extend(worker_order_params(user))
                    current_status = db.execute(order_sql, order_params).fetchone()
                    if not current_status:
                        raise ValueError("Nie znaleziono zlecenia")
                    # Zlecenie gotowe do odbioru lub zakończone może zmieniać wyłącznie administrator
                    # (z wyjątkiem samego zarchiwizowania/przywrócenia przez doradcę).
                    only_archive = set(data.keys()) <= {"archived"}
                    if user["role"] != ROLE_ADMIN and current_status["status"] in ("Gotowe do odbioru", "Zakończone") and not only_archive:
                        raise ValueError("Tylko administrator może zmieniać zlecenie gotowe do odbioru lub zakończone")
                    allowed = {"status"} if user["role"] == ROLE_WORKER else {
                            "client_id", "vehicle_id", "employee_id", "title", "description", "status", "priority", "due_at",
                            "intake_mileage", "fuel_level", "keys_count", "documents", "vehicle_condition", "customer_request",
                            "consent_work", "consent_test_drive", "consent_price_change", "consent_pickup", "released_at", "release_notes",
                            "archived",
                        }
                    if user["role"] == ROLE_WORKER and data.get("status") not in (*ACTIVE_WORKER_STATUSES, "Gotowe do odbioru"):
                        raise ValueError("Pracownik może ustawić tylko aktywny status lub oznaczyć pojazd jako gotowy")
                    fields = []
                    for key, value in data.items():
                        if key not in allowed:
                            continue
                        if key in {"client_id", "vehicle_id", "intake_mileage", "keys_count"}:
                            value = int(value or 0)
                        if key == "employee_id":
                            value = int(value) if value else None
                        if key in {"consent_work", "consent_test_drive", "consent_price_change", "consent_pickup", "archived"}:
                            value = 1 if value in (True, 1, "1", "true", "on") else 0
                        fields.append((key, value))
                    if "client_id" in data or "vehicle_id" in data:
                        current = db.execute("SELECT client_id,vehicle_id FROM orders WHERE id=?", (order_id,)).fetchone()
                        client_id = int(data.get("client_id") or current[0])
                        vehicle_id = int(data.get("vehicle_id") or current[1])
                        if not db.execute("SELECT 1 FROM vehicles WHERE id=? AND client_id=?", (vehicle_id, client_id)).fetchone():
                            raise ValueError("Wybrany pojazd nie należy do klienta")
                    if fields:
                        db.execute(f"UPDATE orders SET {', '.join(f'{key}=?' for key, _ in fields)} WHERE id=?", [value for _, value in fields] + [order_id])
                    if "status" in data:
                        closed_statuses = {"Zakończone", "Anulowane"}
                        if data["status"] in closed_statuses and (current_status["status"] not in closed_statuses or not current_status["closed_at"]):
                            db.execute("UPDATE orders SET closed_at=? WHERE id=?", (local_now().isoformat(timespec="seconds"), order_id))
                        elif data["status"] not in closed_statuses and current_status["status"] in closed_statuses:
                            db.execute("UPDATE orders SET closed_at=NULL WHERE id=?", (order_id,))
                    if "items" in data and user["role"] != ROLE_WORKER:
                        if not isinstance(data["items"], list):
                            raise ValueError("Pozycje zlecenia mają nieprawidłowy format")
                        old_allocations = {
                            row["sku"].upper(): float(row["quantity"])
                            for row in rows(db, """SELECT sku,SUM(stock_deducted) quantity FROM order_items
                                                   WHERE order_id=? AND kind='part' AND TRIM(sku)<>'' GROUP BY UPPER(sku)""", (order_id,))
                        }
                        prepared = []
                        new_allocations = {}
                        for position, item in enumerate(data["items"]):
                            if not str(item.get("name", "")).strip():
                                continue
                            kind = item.get("kind", "service")
                            if kind not in ("service", "part"):
                                raise ValueError("Nieprawidłowy typ pozycji")
                            sku = str(item.get("sku", "")).strip().upper()
                            quantity = float(item.get("quantity") or 1)
                            unit_price = float(item.get("unit_price") or 0)
                            purchase_item_id = int(item.get("purchase_item_id") or 0) or None
                            if quantity <= 0 or unit_price < 0:
                                raise ValueError("Ilość musi być dodatnia, a cena nie może być ujemna")
                            # Części wydawane z magazynu liczymy w pełnych sztukach.
                            if kind == "part":
                                if abs(quantity - round(quantity)) > 1e-9:
                                    raise ValueError("Ilość części musi być liczbą całkowitą (pełne sztuki)")
                                quantity = float(round(quantity))
                            purchase_price = 0
                            stock_deducted = 0
                            if kind == "part" and sku:
                                stock_item = db.execute("SELECT id,quantity,purchase_price FROM inventory WHERE sku=? COLLATE NOCASE", (sku,)).fetchone()
                                if not stock_item:
                                    raise ValueError(f"Część o SKU {sku} nie istnieje w magazynie")
                                purchase_price = float(stock_item["purchase_price"])
                                stock_deducted = quantity
                                new_allocations[sku] = new_allocations.get(sku, 0) + quantity
                            if purchase_item_id:
                                source_item = db.execute("SELECT id,sku,quantity FROM purchase_items WHERE id=?", (purchase_item_id,)).fetchone()
                                if not source_item or source_item["sku"].upper() != sku:
                                    raise ValueError("Nieprawidłowe powiązanie części z dokumentem zakupu")
                            prepared.append((order_id,kind,str(item["name"]).strip(),sku,quantity,unit_price,purchase_price,stock_deducted,purchase_item_id,str(item.get("notes", "")).strip(),position))
                        for sku, quantity in new_allocations.items():
                            stock_item = db.execute("SELECT quantity FROM inventory WHERE sku=? COLLATE NOCASE", (sku,)).fetchone()
                            available_for_order = float(stock_item["quantity"]) + old_allocations.get(sku, 0)
                            if quantity > available_for_order + 1e-9:
                                raise ValueError(f"Za mało części {sku}: dostępne {available_for_order:g}, wymagane {quantity:g}")
                        for sku, quantity in old_allocations.items():
                            db.execute("UPDATE inventory SET quantity=quantity+? WHERE sku=? COLLATE NOCASE", (quantity, sku))
                        db.execute("DELETE FROM purchase_item_allocations WHERE order_id=?", (order_id,))
                        db.execute("DELETE FROM order_items WHERE order_id=?", (order_id,))
                        for sku, quantity in new_allocations.items():
                            db.execute("UPDATE inventory SET quantity=quantity-? WHERE sku=? COLLATE NOCASE", (quantity, sku))
                        for prepared_item in prepared:
                            purchase_item_id = prepared_item[8]
                            if purchase_item_id:
                                source_quantity = db.execute("SELECT quantity FROM purchase_items WHERE id=?", (purchase_item_id,)).fetchone()[0]
                                allocated_elsewhere = db.execute("SELECT COALESCE(SUM(quantity),0) FROM purchase_item_allocations WHERE purchase_item_id=?", (purchase_item_id,)).fetchone()[0]
                                if float(allocated_elsewhere) + float(prepared_item[4]) > float(source_quantity) + 1e-9:
                                    raise ValueError("Ilość części powiązanej z zakupem przekracza ilość z dokumentu")
                            inserted = db.execute("""INSERT INTO order_items(order_id,kind,name,sku,quantity,unit_price,purchase_price,stock_deducted,purchase_item_id,notes,position)
                                                     VALUES(?,?,?,?,?,?,?,?,?,?,?)""", prepared_item)
                            if purchase_item_id:
                                db.execute("""INSERT INTO purchase_item_allocations(purchase_item_id,order_id,order_item_id,quantity)
                                              VALUES(?,?,?,?)""", (purchase_item_id,order_id,inserted.lastrowid,prepared_item[4]))
                        totals = db.execute("""SELECT
                            COALESCE(SUM(CASE WHEN kind='service' THEN quantity*unit_price ELSE 0 END),0),
                            COALESCE(SUM(CASE WHEN kind='part' THEN quantity*unit_price ELSE 0 END),0)
                            FROM order_items WHERE order_id=?""", (order_id,)).fetchone()
                        db.execute("UPDATE orders SET labor_net=?,parts_net=? WHERE id=?", (totals[0], totals[1], order_id))
                    if not fields and ("items" not in data or user["role"] == ROLE_WORKER):
                        raise ValueError("Brak danych do aktualizacji")
                    if data.get("intake_mileage"):
                        db.execute("UPDATE vehicles SET mileage=MAX(mileage,?) WHERE id=(SELECT vehicle_id FROM orders WHERE id=?)", (int(data["intake_mileage"]), order_id))
                    db.execute("UPDATE orders SET updated_at=? WHERE id=?", (local_now().isoformat(timespec="seconds"), order_id))
                    purge_expired_order_photos(db)
                    changes = []
                    if "status" in data and data["status"] != current_status["status"]:
                        changes.append(f"status {current_status['status']}→{data['status']}")
                    if "archived" in data:
                        changes.append("zarchiwizowano" if (data["archived"] in (True, 1, "1", "true", "on")) else "przywrócono")
                    if "items" in data and user["role"] != ROLE_WORKER:
                        changes.append("pozycje/ceny")
                    other = [key for key, _ in fields if key not in ("status", "archived")]
                    if other:
                        changes.append("dane zlecenia")
                    log_audit(db, user, "order.update", "order", order_id, "; ".join(changes) or "aktualizacja")
                    return self.commit_response(db, {"message": "Zlecenie zaktualizowane"})
                if path.startswith("/api/inventory/"):
                    item_id = int(path.rsplit("/", 1)[1])
                    delta = float(data.get("delta", 0))
                    db.execute("UPDATE inventory SET quantity=MAX(0, quantity+?) WHERE id=?", (delta, item_id))
                    log_audit(db, user, "inventory.adjust", "inventory", item_id, f"Korekta stanu o {delta:+g}")
                    return self.commit_response(db, {"message": "Stan magazynowy zaktualizowany"})
            except (ValueError, sqlite3.Error) as exc:
                return self.json_response({"error": str(exc)}, 400)
        return self.json_response({"error": "Nieznany endpoint"}, 404)


class WorkshopServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


if __name__ == "__main__":
    init_db()
    port = int(os.environ.get("PORT", "8080"))
    host = os.environ.get("HOST", "127.0.0.1")
    server = WorkshopServer((host, port), Handler)
    print(f"Auto Centrum Nova działa na http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nZatrzymano serwer")
    finally:
        server.server_close()
