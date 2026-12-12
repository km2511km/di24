#!/usr/bin/env bash
# deploy.sh — Vorbereitung/Deploy-Hilfe. Standard ist Dry-Run.
# Ohne --apply wird nichts ausgeführt oder gebucht.
set -euo pipefail

APPLY=0
if [[ "${1:-}" == "--apply" ]]; then
  APPLY=1
fi

echo "Modus: $([[ $APPLY -eq 1 ]] && echo 'APPLY (Freigabe erforderlich)' || echo 'DRY-RUN')"
echo
echo "1. Prüfen: HTML/CSS/Rechtstexte vorhanden und Platzhalter bewusst offen?"
echo "2. Hosting-Vertrag wählen; DNS-Ziele (apex/www) und SSL setzen."
echo "3. Dateien hochladen: index.html, styles.css, impressum.html, datenschutz.html, widerruf.html"
echo "4. Prüfen: HTTPS, Links, Rechtstexte, keine offenen Platzhalter im Live-Text."
echo "5. Erst danach: Digistore24-Upload/Produktlive (separat, DRY_RUN)."

if [[ $APPLY -eq 0 ]]; then
  echo
  echo "Dry-Run: keine Änderung, keine Buchung. Für einen echten Lauf: --apply (mit Freigabe)."
  exit 0
fi

if [[ "${2:-}" != "--confirm-freigabe" ]]; then
  echo "Fehlende Freigabe: --apply --confirm-freigabe." >&2
  exit 2
fi

echo
echo "Apply: Hier müssten mit Freigabe und gültigen Credentials die konkreten Schritte laufen."
echo "Dieses Skript führt keine kostspielige Buchung aus."
