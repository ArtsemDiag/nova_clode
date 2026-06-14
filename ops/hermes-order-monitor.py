#!/usr/bin/env python3
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request


NOVA_URL = os.environ.get("NOVA_URL", "").strip().rstrip("/")
TOKEN = os.environ.get("NOVA_INTEGRATION_TOKEN", "").strip()
HERMES_BIN = os.environ.get("HERMES_BIN", "/home/hermes/.local/bin/hermes")


def api(path, method="GET", payload=None):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(
        NOVA_URL + path,
        data=data,
        method=method,
        headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.load(response)


def format_message(items):
    lines = [f"Nova Workshop: {len(items)} zlecenie(-a) wymaga uwagi", ""]
    for item in items:
        phone = f" · tel. {item['client_phone']}" if item.get("client_phone") else ""
        lines.extend([
            f"• {item['number']} · {item['registration']} · {item['status']}",
            f"  {item['reason']}",
            f"  {item['client_name']}{phone} · {item['employee_name']}",
        ])
    lines.append("")
    lines.append("Szczegóły: " + NOVA_URL + "/#orders")
    return "\n".join(lines)


def main():
    if not TOKEN:
        raise RuntimeError("NOVA_INTEGRATION_TOKEN is not configured")
    if not NOVA_URL:
        raise RuntimeError("NOVA_URL is not configured")
    result = api("/api/integrations/hermes/notifications")
    items = result.get("notifications") or []
    if not result.get("enabled") or not items:
        print(json.dumps({"status": "idle", "count": 0}))
        return
    target = result.get("target") or "telegram"
    message = format_message(items)
    process = subprocess.run(
        [HERMES_BIN, "send", "--to", target, "--file", "-", "--json"],
        input=message, text=True, capture_output=True, timeout=60,
    )
    if process.returncode:
        raise RuntimeError((process.stderr or process.stdout or "Hermes send failed").strip())
    api("/api/integrations/hermes/notifications/ack", "POST", {
        "target": target,
        "delivered": [{key: item[key] for key in ("key", "order_id", "rule_key", "fingerprint")} for item in items],
    })
    print(json.dumps({"status": "sent", "count": len(items), "target": target}))


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError, subprocess.SubprocessError, urllib.error.URLError, ValueError) as exc:
        print(json.dumps({"status": "error", "error": str(exc)[:500]}), file=sys.stderr)
        raise SystemExit(1)
