#!/usr/bin/env python3
"""
push_to_digistore24.py — Dry-Run-Prüfung und optionaler Upload für Digistore24.

Standard: DRY_RUN = True. Es wird nichts übertragen.
Echter Upload nur mit --apply UND DIGISTORE24_API_URL + DIGISTORE24_API_KEY.

Die 24h-Regel wird gegen queue/launch_schedule.json geprüft:
- Abschluss desselben Launches (Slot LAUNCHED, last_upload == launched_at) ist erlaubt;
  die 24h-Sperre gilt dann fuer den Folgeslot, nicht fuer den eigenen Entwurfs-Upload.
- Andernfalls: Slot muss ALLOWED_NOW sein und last_upload_timestamp + 24h darf nicht
  in der Zukunft liegen.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_PACKAGE = BASE_DIR / "output" / "06_digistore24_package.json"
DEFAULT_SCHEDULE = BASE_DIR / "queue" / "launch_schedule.json"
DEFAULT_LOG = BASE_DIR / "output" / "06_push_log.jsonl"

DRY_RUN = True
MIN_GAP = timedelta(hours=24)


def parse_ts(value: str | None) -> datetime | None:
    if not value:
        return None
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def fmt(dt: datetime | None) -> str:
    return dt.isoformat(timespec="seconds").replace("+00:00", "Z") if dt else ""


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def gate_state(schedule: dict, slot_name: str, now: datetime) -> tuple[bool, str, str]:
    slots = schedule.get("slots", {})
    slot = slots.get(slot_name)
    if slot is None:
        return False, f"Unbekannter Slot: {slot_name}", ""

    last = parse_ts(schedule.get("last_upload_timestamp"))
    launched_at = parse_ts(slot.get("launched_at"))

    # Option A: Upload ist Abschluss desselben Launches, kein neuer Launch.
    if slot.get("status") == "LAUNCHED" and last and launched_at and last == launched_at:
        return True, "Abschluss desselben Launches (Upload) — 24h-Sperre gilt fuer den Folgeslot", fmt(launched_at)

    if last is not None and now < last + MIN_GAP:
        return False, f"24h nicht abgelaufen (letzter Upload {fmt(last)})", fmt(last + MIN_GAP)

    if slot.get("status") != "ALLOWED_NOW":
        return False, f"Slot nicht freigegeben ({slot.get('status')})", fmt(parse_ts(slot.get("allowed_at")))

    return True, "24h-Fenster frei und Slot ALLOWED_NOW", fmt(parse_ts(slot.get("allowed_at")))


def validate(package: dict) -> list[str]:
    errors: list[str] = []
    product = package.get("produkt", {})
    name = str(product.get("name", ""))
    desc = str(product.get("kurzbeschreibung", ""))
    if len(name) > 70:
        errors.append(f"Produktname zu lang: {len(name)} > 70")
    if len(desc) > 300:
        errors.append(f"Kurzbeschreibung zu lang: {len(desc)} > 300")
    if product.get("waehrung") != "EUR":
        errors.append("Währung muss EUR sein")
    if product.get("produkttyp") != "digital":
        errors.append("Produkttyp muss digital sein")
    price = product.get("preis_eur")
    if not isinstance(price, (int, float)) or price <= 0:
        errors.append("Preis muss positiv sein")
    return errors


def log_event(entry: dict) -> None:
    DEFAULT_LOG.parent.mkdir(parents=True, exist_ok=True)
    with DEFAULT_LOG.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Digistore24-Paket prüfen/fachlich vorbereiten (Default Dry-Run).")
    parser.add_argument("--package", default=str(DEFAULT_PACKAGE))
    parser.add_argument("--schedule", default=str(DEFAULT_SCHEDULE))
    parser.add_argument("--slot", default="slot_1")
    parser.add_argument("--apply", action="store_true", help="Echten Upload versuchen (nur mit API-Konfiguration)")
    args = parser.parse_args(argv)

    package = load_json(Path(args.package))
    schedule = load_json(Path(args.schedule))
    errors = validate(package)
    if errors:
        for error in errors:
            print(f"FEHLER: {error}")
        return 1

    now = datetime.now(timezone.utc)
    allowed, reason, next_allowed = gate_state(schedule, args.slot, now)

    print(f"Produkt: {package['produkt']['name']}")
    print(f"Preis: {package['produkt']['preis_eur']} EUR | Slot: {args.slot}")
    print(f"Gate: {reason}" + (f" | frühester Freigabe: {next_allowed}" if next_allowed else ""))

    if not allowed:
        log_event({
            "timestamp": fmt(now),
            "event": "PUSH_BLOCKED",
            "slot": args.slot,
            "reason": reason,
            "dry_run": DRY_RUN,
        })
        return 2

    payload = {
        "product": {
            "name": package["produkt"]["name"],
            "description": package["produkt"]["kurzbeschreibung"],
            "price": package["produkt"]["preis_eur"],
            "currency": package["produkt"]["waehrung"],
            "type": package["produkt"]["produkttyp"],
            "version": package["produkt"]["version"],
        },
        "files": package["produkt"].get("dateien", []),
        "affiliate_commission_percent": package["affiliate"]["provision_prozent"],
    }

    if not args.apply:
        print(f"DRY_RUN: Payload erzeugt, nicht übertragen.")
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        log_event({"timestamp": fmt(now), "event": "PUSH_DRY_RUN", "slot": args.slot, "dry_run": True})
        return 0

    api_url = os.getenv("DIGISTORE24_API_URL", "").strip()
    api_key = os.getenv("DIGISTORE24_API_KEY", "").strip()
    if not api_url or not api_key:
        print("APPLY nicht möglich: DIGISTORE24_API_URL und DIGISTORE24_API_KEY fehlen.")
        print("Kein Upload ausgeführt.")
        log_event({"timestamp": fmt(now), "event": "PUSH_APPLY_BLOCKED_NO_CONFIG", "slot": args.slot, "dry_run": False})
        return 3

    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        api_url,
        data=body,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            status = response.status
            raw = response.read()
    except urllib.error.HTTPError as exc:
        print(f"Upload fehlgeschlagen: HTTP {exc.code}")
        log_event({"timestamp": fmt(now), "event": "PUSH_APPLY_ERROR", "slot": args.slot, "http_status": exc.code})
        return 4
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        print(f"Upload fehlgeschlagen: {exc}")
        log_event({"timestamp": fmt(now), "event": "PUSH_APPLY_ERROR", "slot": args.slot, "error": str(exc)})
        return 4

    response_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "output",
        "06_push_response.json",
    )
    with open(response_path, "w", encoding="utf-8") as fh:
        fh.write(raw.decode("utf-8", errors="replace"))
    print(f"Upload erfolgt (HTTP {status}).")
    print(f"Antwort gespeichert: 06_push_response.json ({len(raw)} Bytes)")
    log_event({"timestamp": fmt(now), "event": "PUSH_APPLIED", "slot": args.slot, "http_status": status})
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
