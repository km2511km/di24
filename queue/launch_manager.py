#!/usr/bin/env python3
"""
launch_manager.py — 24h-Launch-Queue fuer Digistore24.

Regel: maximal 1 Produkt / 24 Stunden. Der zeitlich maessig naechste Slot wird
freigegeben, solange seit dem letzten Upload mindestens 24 Stunden vergangen sind.
Sonst wird der Upload blockiert und der frueheste Freigabe-Zeitpunkt angezeigt.

Beispiele:
    python launch_manager.py status
    python launch_manager.py release
    python launch_manager.py launch --slot slot_1 --apply
    python launch_manager.py log

Zeitstempel sind UTC-ISO8601 (Z). Fuer Tests kann --now <ISO8601> gesetzt werden.
Ohne --apply wird nur geplant (Dry-Run); es wird keine Datei veraendert.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
SCHEDULE_PATH = BASE_DIR / "launch_schedule.json"
LOG_PATH = BASE_DIR / "launch_log.jsonl"
RUN_LOG_PATH = BASE_DIR.parent / "data" / "pipeline_run_log.json"

MIN_GAP = timedelta(hours=24)
SLOTS = tuple(f"slot_{i}" for i in range(1, 6))

QUEUED = "QUEUED"
ALLOWED = "ALLOWED_NOW"
BLOCKED = "BLOCKED_24H_WINDOW"
LAUNCHED = "LAUNCHED"

EXIT_OK = 0
EXIT_WAITING = 2
EXIT_ERROR = 1


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def parse_ts(value: str | None) -> datetime | None:
    if not value:
        return None
    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def fmt(dt: datetime | None) -> str:
    return dt.isoformat(timespec="seconds").replace("+00:00", "Z") if dt else ""


def blank_slot() -> dict:
    return {
        "opportunity_id": None,
        "status": QUEUED,
        "allowed_at": None,
        "launched_at": None,
        "package_path": None,
        "note": "",
    }


def default_schedule() -> dict:
    return {
        "version": 1,
        "min_gap_hours": 24,
        "max_products_per_window": 1,
        "last_upload_timestamp": None,
        "slots": {slot: blank_slot() for slot in SLOTS},
        "updated_at": fmt(utcnow()),
    }


def save_schedule(schedule: dict) -> None:
    schedule["updated_at"] = fmt(utcnow())
    tmp = SCHEDULE_PATH.with_name(SCHEDULE_PATH.name + ".tmp")
    tmp.write_text(json.dumps(schedule, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(SCHEDULE_PATH)


def load_schedule() -> dict:
    if SCHEDULE_PATH.exists():
        schedule = json.loads(SCHEDULE_PATH.read_text(encoding="utf-8"))
        schedule.setdefault("slots", {})
        for slot in SLOTS:
            schedule["slots"].setdefault(slot, blank_slot())
        return schedule
    schedule = default_schedule()
    save_schedule(schedule)
    return schedule


def ensure_run_log() -> dict:
    """Legt das LLM-/Lauf-Protokoll an, falls es noch nicht existiert."""
    if RUN_LOG_PATH.exists():
        return json.loads(RUN_LOG_PATH.read_text(encoding="utf-8"))
    RUN_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "config": {
            "llm_primary": "nvidia_nim",
            "llm_fallback": "google_gemini",
            "nim_model": "nvidia/llama-3.3-nemotron-super-49b-v1",
            "gemini_fast_models": ["gemini-3.8-flash", "gemini-3.5-flash-lite"],
            "gemini_deep_models": ["gemini-4-carbon", "gemini-4-neon", "gemini-3.1-pro"],
            "fallback_trigger": ["404", "429", "5xx", "timeout"],
            "min_gap_hours": 24,
        },
        "events": [],
    }
    tmp = RUN_LOG_PATH.with_name(RUN_LOG_PATH.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(RUN_LOG_PATH)
    return data


def log_event(event: str, slot: str, detail: dict) -> None:
    entry = {
        "timestamp": fmt(utcnow()),
        "event": event,
        "slot": slot,
        "llm_primary": "nvidia_nim",
        "llm_fallback_used": False,
        "llm_note": "Launch-Manager ruft selbst kein LLM; Fallback gilt fuer Agent-Aufrufe.",
        **detail,
    }
    with LOG_PATH.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")

    run_log = ensure_run_log()
    run_log["events"].append(entry)
    run_log["events"] = run_log["events"][-200:]
    tmp = RUN_LOG_PATH.with_name(RUN_LOG_PATH.name + ".tmp")
    tmp.write_text(json.dumps(run_log, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(RUN_LOG_PATH)


def gate_slot(schedule: dict) -> str | None:
    """Der zeitlich maessig naechste Slot: erster Slot, der noch nicht live ist."""
    for slot in SLOTS:
        if schedule["slots"][slot]["status"] != LAUNCHED:
            return slot
    return None


def compute_next(schedule: dict, now: datetime) -> tuple[str | None, bool, str]:
    """Setzt allowed_at/status fuer den Gate-Slot. Rückgabe: (slot, ready, grund)."""
    slots = schedule["slots"]
    slot = gate_slot(schedule)
    if slot is None:
        return None, False, "Kein offener Slot mehr (alle 5 verbraucht)."

    last = parse_ts(schedule.get("last_upload_timestamp"))
    if last is None:
        slots[slot]["allowed_at"] = fmt(now)
        slots[slot]["status"] = ALLOWED
        return slot, True, "Kein Upload vorhanden — Slot frei."

    allowed = last + MIN_GAP
    slots[slot]["allowed_at"] = fmt(allowed)
    if now >= allowed:
        slots[slot]["status"] = ALLOWED
        return slot, True, f"24h-Fenster abgelaufen (letzter Upload {fmt(last)})."

    slots[slot]["status"] = BLOCKED
    remaining = allowed - now
    hours = int(remaining.total_seconds() // 3600) + (
        1 if remaining.total_seconds() % 3600 else 0
    )
    return slot, False, f"Naechster Upload erst {fmt(allowed)} (ca. {hours} h)."


def print_table(
    schedule: dict, now: datetime, slot: str | None, ready: bool, grund: str
) -> None:
    slots = schedule["slots"]
    print(f"Stand: {fmt(now)}")
    print(f"Letzter Upload: {schedule.get('last_upload_timestamp') or '—'}")
    print()
    print(f"{'Slot':<8}{'Status':<30}{'Fähig ab':<26}{'Letzter Launch'}")
    print("-" * 92)
    for name in SLOTS:
        slot_data = slots[name]
        print(
            f"{name:<8}{slot_data['status']:<30}{slot_data['allowed_at'] or '—':<26}{slot_data['launched_at'] or '—'}"
        )
    print()
    if ready and slot:
        print(f"FREITIG: {grund}  ->  `launch --slot {slot} --apply`")
    else:
        print(f"BLOCKIERT: {grund}")


def cmd_status(schedule: dict, now: datetime) -> int:
    slot, ready, grund = compute_next(schedule, now)
    print_table(schedule, now, slot, ready, grund)
    if slot is None:
        print("\nAlle Slots sind bereits live.")
        return EXIT_OK
    if ready:
        print(f"\nNächster Slot: {slot} — bereit zur Freigabe (mit --apply committen).")
        return EXIT_OK
    print(f"\nNächster Slot: {slot} — wartet auf das 24h-Fenster.")
    return EXIT_WAITING


def cmd_release(schedule: dict, now: datetime) -> int:
    slot, ready, grund = compute_next(schedule, now)
    save_schedule(schedule)
    log_event("RELEASE", slot or "-", {"ready": ready, "grund": grund})
    print_table(schedule, now, slot, ready, grund)
    return EXIT_OK if ready else EXIT_WAITING


def cmd_launch(schedule: dict, slot_name: str, apply: bool, now: datetime) -> int:
    slots = schedule["slots"]
    if slot_name not in slots:
        print(f"Unbekannter Slot: {slot_name} (erlaubt: {', '.join(SLOTS)})")
        return EXIT_ERROR

    gate = gate_slot(schedule)
    if slot_name != gate:
        print(f"[BLOCKED] {slot_name}: erst {gate} freigeben (Reihenfolge).")
        log_event("BLOCKED", slot_name, {"grund": "reihenfolge", "erwartet": gate})
        return EXIT_WAITING

    slot, ready, grund = compute_next(schedule, now)
    if not ready:
        print(f"[BLOCKED] {slot_name}: 24h-Fenster nicht abgelaufen. {grund}")
        log_event("BLOCKED", slot_name, {"grund": grund})
        return EXIT_WAITING

    timestamp = fmt(now)
    if not apply:
        print(f"[DRY-RUN] Würde {slot_name} jetzt launchen (ts={timestamp}).")
        print(f"  Danach: letzter Upload = {timestamp}")
        print(f"  Nächster Upload frühesteit: {fmt(now + MIN_GAP)}")
        log_event("LAUNCH_PLANNED", slot_name, {"timestamp": timestamp})
        return EXIT_OK

    slots[slot_name]["status"] = LAUNCHED
    slots[slot_name]["launched_at"] = timestamp
    schedule["last_upload_timestamp"] = timestamp

    nächster = gate_slot(schedule)
    if nächster:
        slots[nächster]["allowed_at"] = fmt(now + MIN_GAP)
        slots[nächster]["status"] = BLOCKED
        slots[nächster]["note"] = f"24h-Fenster ab {fmt(now + MIN_GAP)}"

    save_schedule(schedule)
    log_event("LAUNCH", slot_name, {"timestamp": timestamp, "dry_run": False})
    print(f"[LAUNCH] {slot_name} committet: {timestamp}")
    print(f"Letzter Upload: {timestamp}")
    if nächster:
        print(f"Nächster Upload frühesteit: {fmt(now + MIN_GAP)} ({nächster})")
    return EXIT_OK


def cmd_log(limit: int) -> int:
    if not LOG_PATH.exists():
        print("Noch kein Protokoll.")
        return EXIT_OK
    lines = LOG_PATH.read_text(encoding="utf-8").splitlines()[-limit:]
    for line in lines:
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            print(line)
            continue
        print(
            f"{entry.get('timestamp','')}  {entry.get('event',''):<16} "
            f"{entry.get('slot',''):<8} {json.dumps({k: v for k, v in entry.items() if k not in {'timestamp','event','slot'}}, ensure_ascii=False)}"
        )
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--now",
        help="Test-Hook: aktuelle UTC-Zeit als ISO-8601 überschreiben (z. B. 2026-12-12T12:00:00Z)",
    )

    parser = argparse.ArgumentParser(
        description="24h-Launch-Queue: max. 1 Produkt alle 24 Stunden.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("status", parents=[common], help="Queue anzeigen")
    sub.add_parser("release", parents=[common], help="Freigabe/Fenster neu berechnen und speichern")
    sub.add_parser("init", parents=[common], help="Queue anlegen (falls nicht vorhanden)")

    log_parser = sub.add_parser("log", parents=[common], help="Protokoll anzeigen")
    log_parser.add_argument("--limit", type=int, default=20)

    launch_parser = sub.add_parser("launch", parents=[common], help="Slot als gestartet markieren")
    launch_parser.add_argument("--slot", required=True, choices=SLOTS)
    launch_parser.add_argument(
        "--apply",
        action="store_true",
        help="Committen (ohne --apply nur Dry-Run/Plan)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    now = parse_ts(args.now) or utcnow()

    if args.command == "init":
        ensure_run_log()
        schedule = load_schedule()
        slot, ready, grund = compute_next(schedule, now)
        save_schedule(schedule)
        print(f"Schedule: {SCHEDULE_PATH}")
        print(f"Run-Log:  {RUN_LOG_PATH}")
        print_table(schedule, now, slot, ready, grund)
        return EXIT_OK

    schedule = load_schedule()

    if args.command == "status":
        return cmd_status(schedule, now)
    if args.command == "release":
        return cmd_release(schedule, now)
    if args.command == "launch":
        return cmd_launch(schedule, args.slot, args.apply, now)
    if args.command == "log":
        return cmd_log(args.limit)
    print(f"Unbekannter Befehl: {args.command}")
    return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
