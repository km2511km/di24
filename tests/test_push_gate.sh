#!/usr/bin/env bash
# Tests fuer die Push-Gate-Logik (Option A): Upload ist Abschluss desselben Launches.
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
TMP="$(mktemp -d)"
mkdir -p "$TMP/queue" "$TMP/output"
cp "$SCRIPT_DIR/output/push_to_digistore24.py" "$TMP/output/"
cp "$SCRIPT_DIR/output/06_digistore24_package.json" "$TMP/output/"
cp "$SCRIPT_DIR/queue/launch_manager.py" "$TMP/queue/"
cp "$SCRIPT_DIR/queue/launch_schedule.json" "$TMP/queue/"
cd "$TMP" || exit 1

PASS=0
FAIL=0
OUT=""
RC=0

expect() {
  local name="$1" expected="$2"
  if [ "$RC" = "$expected" ]; then
    echo "PASS  $name"; PASS=$((PASS + 1))
  else
    echo "FAIL  $name (erwartet $expected, erhalten $RC)"
    printf '%s\n' "$OUT" | head -12
    FAIL=$((FAIL + 1))
  fi
}

contains() {
  local name="$1" needle="$2"
  if printf '%s' "$OUT" | grep -qF -- "$needle"; then
    echo "PASS  $name"; PASS=$((PASS + 1))
  else
    echo "FAIL  $name (fehlt: $needle)"; FAIL=$((FAIL + 1))
  fi
}

run() { OUT="$(python3 "$@" 2>&1)"; RC=$?; }

echo "== 1: frischer Zustand, Push slot_1 =="
run output/push_to_digistore24.py
expect "Exit 0" 0
contains "Dry-Run wird gemerkt" "DRY_RUN"

echo "== 2: Queue-Start, dann Push slot_1 (Abschluss desselben Launches) =="
run queue/launch_manager.py launch --slot slot_1 --apply
expect "Queue-Exit 0" 0

run output/push_to_digistore24.py
expect "Push nach Queue-Start Exit 0" 0
contains "Als Abschluss desselben Launches erkannt" "Abschluss desselben Launches"

echo "== 3: Folgeslot slot_2 bleibt gesperrt =="
run output/push_to_digistore24.py --slot slot_2
expect "Push slot_2 Exit 2" 2
contains "24h-Begründung" "24h nicht abgelaufen"

echo "== 4: nach 25h ist slot_2 frei (C1) =="
python3 - <<'PY'
import json
from datetime import datetime, timedelta
from pathlib import Path

p = Path("queue/launch_schedule.json")
d = json.loads(p.read_text(encoding="utf-8"))
last = datetime.fromisoformat(d["last_upload_timestamp"].replace("Z", "+00:00")) - timedelta(hours=25)
d["last_upload_timestamp"] = last.strftime("%Y-%m-%dT%H:%M:%SZ")
d["slots"]["slot_2"]["status"] = "ALLOWED_NOW"
d["slots"]["slot_2"]["allowed_at"] = (last + timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%SZ")
p.write_text(json.dumps(d, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
print("Schedule auf +25h gesetzt")
PY

run output/push_to_digistore24.py --slot slot_2
expect "Push slot_2 nach Fenster Exit 0" 0
contains "Freigabe fuer Folgeslot" "24h-Fenster frei"

echo
echo "==== $PASS bestanden, $FAIL fehlgeschlagen ===="
[ "$FAIL" -eq 0 ]
