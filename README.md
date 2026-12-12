# di24

Repository: `km2511km/di24` (öffentlich).

Gerüst für die 8-Agenten-Pipeline und die 24h-Launch-Queue (Stand: 12.12.2026).

## Aufbau

```
digistore24_pipeline/
├── agents/     8 Agenten-Spezifikationen (agent_01 … agent_08)
├── data/       Inputs der Agenten (01…, 02…, 03…)
├── output/     Produkt, Digistore24-Paket, Kampagne/v1.1
├── web/       Landingpage, Danke-Seite, Rechtstexte, Deploy-Paket
├── queue/      launch_schedule.json, launch_manager.py, launch_log.jsonl
├── tools/      llm_fallback.py (NIM primär, Gemini Fallback)
└── tests/      test_launch_manager.sh, test_push_gate.sh, test_llm_fallback.py
```

## Start

```bash
python3 queue/launch_manager.py init
python3 queue/launch_manager.py status
python3 queue/launch_manager.py launch --slot slot_1 --apply
```

- Ohne `--apply` ist jeder Launch ein Dry-Run (nur geplant, keine Änderung).
- Blockiert wird automatisch, wenn seit dem letzten Upload < 24 h vergangen sind; die Ausgabe nennt den genauen frühesten Zeitpunkt.
- Die Queue läuft strikt in Reihenfolge slot_1 → slot_5.

## Tests

```bash
bash tests/test_launch_manager.sh
```

26 Checks: Dry-Run schreibt nichts, Blockade innerhalb von 24 h (Status
`BLOCKED_24H_WINDOW`), Freigabe nach 25 h (`ALLOWED_NOW`), Reihenfolge,
konsistente Zeitstempel/JSON und das Run-Log in `data/pipeline_run_log.json`.

Push-Gate (Option A): `bash tests/test_push_gate.sh` — 9 Checks. Der Upload für
slot_1 ist erlaubt, wenn slot_1 `LAUNCHED` ist und `last_upload == launched_at`
(Abschluss desselben Launches); der Folgeslot bleibt in den 24 h gesperrt. Nach
+25 h ist slot_2 wieder frei.

LLM-Tests (mockt, ohne Live-API): `python3 -m unittest discover -s tests -p "test_llm_fallback.py"`
— 8 Tests inkl. 404/429/5xx-Kette, Deep-Chain und fehlende Keys.

## LLM-Fallback (NIM → Gemini)

```bash
python3 tools/llm_fallback.py --selftest
python3 tools/llm_fallback.py --dry-run "Systemprompt" "Nutzerprompt"
python3 tools/llm_fallback.py "Systemprompt" "Nutzerprompt" --json-out data/last_call.json
```

Fallback bei HTTP 404/429/5xx und Timeouts; bei `--deep` zuerst die tiefen Gemini-Modelle,
danach die schnellen. Metadaten (Provider, Modell, Fallback-Flag) gehen mit
`--json-out` ins JSON. Kein API-Key wird ausgegeben.

## GitHub Pages (statisch)

Die Seite in `web/` ist statisch (HTML/CSS, kein Build-Schritt).
`.github/workflows/deploy-pages.yml` veröffentlicht `./web` per GitHub Actions:

1. Das öffentliche Repository `km2511km/di24` ist vorhanden; der Stand wird auf
   Branch `main` gepusht.
2. Settings → Pages → Build and deployment → Source: **GitHub Actions**.
3. Nach dem Push läuft der Workflow; die URL ist
   `https://km2511km.github.io/di24/`.

Es gibt keine `vercel.json` und keinen `.vercel`-Ordner im Projekt; die Vercel-Integration
entfernst du in den GitHub-/Vercel-Einstellungen. Alle Links sind relativ, der
Unterpfad `/di24/` funktioniert deshalb ohne Änderung.

Nach dem Deployment prüfe ich die fünf Seiten (HTTPS/Zertifikat/HTTP 200) und schreibe
die URLs erst dann ins Paket, wenn alle grün sind.

## Bewusst noch nicht automatisiert

- Agent 01–06 und 08 brauchen echte Inputs (Recherche, Produktinhalte, Landingpage).
  Es werden keine Marktdaten, Bewertungen, Preise oder Erfolgsversprechen erfunden.
- Keine Domain-Buchung, kein echtes Hosting, kein Upload in Digistore24 — alles nur
  als Paket/Dry-Run bis zur expliziten Freigabe.
