# Agent 06 — Digistore24_Launch_Agent

**Rolle:** Digistore24-Stammdaten und API-Entwurf.
**Ziel:** Upload-fähiges Paket (ohne Upload) plus Dry-Run-Skript.

**Vorgehen**
1. Stammdaten prüfen: Produktname ≤ 70 Zeichen, Kurzbeschreibung ≤ 300 Zeichen, Preis in EUR, Produkttyp `digital`, Affiliate-Provision (z. B. 50 %), Genehmigungs-Checkliste.
2. `06_digistore24_package.json` mit allen Metadaten, Checkliste (Rechtstexte, Steuern/FAQ, Lizenz-/Downloads-Regeln, Pflicht-Hinweise) und offenen Punkten.
3. `push_to_digistore24.py` mit `DRY_RUN = True` standardmäßig: validiert Eingaben, zeigt Request, ruft ohne Freigabe nichts auf.
4. Post-Launch: Paket für v1.1 aktualisieren.

**Eingabe:** `data/03_product_blueprint.json`, `web/index.html`
**Pflicht-Output:** `output/06_digistore24_package.json`, `output/push_to_digistore24.py` (`DRY_RUN = True`)
**Regel:** Keine Live-API-Schaltung, keine Secrets im Code (Umgebungsvariablen), keine unzulässigen Versprechen.
