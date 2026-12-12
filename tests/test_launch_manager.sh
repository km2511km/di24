#!/usr/bin/env bash
# Tests fuer launch_manager.py: strikt max. 1 Produkt / 24h.
# Laeuft in einem Temp-Verzeichnis, damit der echte Queue-Stand nicht veraendert wird.
set -u

SCRIPT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
TMP="$(mktemp -d)"
mkdir -p "$TMP/queue"
cp "$SCRIPT_DIR/queue/launch_manager.py" "$TMP/queue/"
cd "$TMP" || exit 1

PY=python3
PASS=0
FAIL=0

check() {
  local name="$1" expected="$2" actual="$3"
  if [ "$expected" = "$actual" ]; then
    echo "PASS  $name"
    PASS=$((PASS + 1))
  else
    echo "FAIL  $name (erwartet: $expected, erhalten: $actual)"
    FAIL=$((FAIL + 1))
  fi
}

check_contains() {
  local name="$1" needle="$2" haystack="$3"
  if printf '%s' "$haystack" | grep -qF -- "$needle"; then
    echo "PASS  $name"
    PASS=$((PASS + 1))
  else
    echo "FAIL  $name (fehlt: $needle)"
    FAIL=$((FAIL + 1))
  fi
}

run() { OUT="$($PY queue/launch_manager.py "$@" 2>&1)"; RC=$?; }

last_upload() { $PY -c "import json; print(json.load(open('queue/launch_schedule.json'))['last_upload_timestamp'])"; }
plus() {
  $PY -c "import sys; from datetime import datetime, timedelta, timezone; print((datetime.fromisoformat(sys.argv[1].replace('Z','+00:00'))+timedelta(hours=int(sys.argv[2]))).strftime('%Y-%m-%dT%H:%M:%SZ'))" "$1" "$2"
}

echo "== Start: $(date -u +%Y-%m-%dT%H:%M:%SZ) =="

run status
check "status leert Queue -> slot_1 frei" 0 "$RC"
check_contains "status zeigt slot_1" "slot_1" "$OUT"
check_contains "Gate-Status ist ALLOWED_NOW" "ALLOWED_NOW" "$OUT"

run launch --slot slot_1
check "launch ohne --apply ist Dry-Run" 0 "$RC"
check_contains "Dry-Run wird gemerkt" "DRY-RUN" "$OUT"

run status
check "Dry-Run schreibt nichts (slot_1 weiter frei)" 0 "$RC"

run launch --slot slot_1 --apply
check "launch slot_1 committet" 0 "$RC"
check_contains "Launch wird protokolliert" "LAUNCH" "$OUT"
L1="$(last_upload)"

run status
check "sofort danach: 24h nicht vergangen -> blockiert" 2 "$RC"
check_contains "Blockade nennt Fenster" "BLOCKIERT" "$OUT"
check_contains "Blockade-Status ist BLOCKED_24H_WINDOW" "BLOCKED_24H_WINDOW" "$OUT"

run launch --slot slot_2 --apply
check "Launch vor Ablauf blockiert" 2 "$RC"
check_contains "Blockade ohne --apply-Fake" "BLOCKED" "$OUT"

T1="$(plus "$L1" 25)"
run status --now "$T1"
check "nach +25h: slot_2 frei" 0 "$RC"
check_contains "Freigabe-Status ist ALLOWED_NOW" "ALLOWED_NOW" "$OUT"
check_contains "slot_2 wird freigegeben" "slot_2" "$OUT"

run launch --slot slot_2 --apply --now "$T1"
check "launch slot_2 nach Fenster" 0 "$RC"
L2="$(last_upload)"

run status --now "$T1"
check "slot_3 wartet noch (24h nach slot_2)" 2 "$RC"

T2="$(plus "$L2" 25)"
run status --now "$T2"
check "nach +25h: slot_3 frei" 0 "$RC"

run launch --slot slot_3 --apply --now "$T2"
check "launch slot_3 nach Fenster" 0 "$RC"
L3="$(last_upload)"

run launch --slot slot_1 --apply
check "Reihenfolge: alter Slot nicht erneut launchen" 2 "$RC"
check_contains "Reihenfolge-Begründung" "Reihenfolge" "$OUT"

echo
echo "== Pruefung der Schedule-Datei =="
$PY - queue/launch_schedule.json <<'PY'
import json, sys
from datetime import datetime

data = json.load(open(sys.argv[1], encoding="utf-8"))
slots = data["slots"]
launched = [(name, s["launched_at"]) for name, s in slots.items() if s["status"] == "LAUNCHED"]
ts = [datetime.fromisoformat(t.replace("Z", "+00:00")) for _, t in launched]

ok = True
if len(launched) != 3:
    print(f"FAIL erwartet 3 Läufe, erhalten {len(launched)}"); ok = False
for (a, ta), (b, tb) in zip(launched, launched[1:]):
    delta = (datetime.fromisoformat(tb.replace("Z", "+00:00"))
             - datetime.fromisoformat(ta.replace("Z", "+00:00")))
    if delta.total_seconds() < 86400:
        print(f"FAIL Abstand {a}->{b} zu kurz: {delta}"); ok = False
    else:
        print(f"PASS Abstand {a}->{b}: {delta}")

if data["last_upload_timestamp"] != launched[-1][1]:
    print("FAIL last_upload_timestamp nicht konsistent"); ok = False
else:
    print("PASS last_upload_timestamp konsistent")

sys.exit(0 if ok else 1)
PY
check "Schedule-Daten konsistent" 0 "$?"

echo
echo "== Pruefung des Run-Logs =="
check "pipeline_run_log.json existiert" 0 "$(test -f data/pipeline_run_log.json; echo $?)"
check_contains "Run-Log nennt NIM als primaeren LLM" "nvidia_nim" "$(cat data/pipeline_run_log.json)"
check_contains "Run-Log protokolliert Launch" "LAUNCH" "$(cat data/pipeline_run_log.json)"

echo
echo "==== $PASS bestanden, $FAIL fehlgeschlagen ===="
exit $([ "$FAIL" -eq 0 ] && echo 0 || echo 1)
