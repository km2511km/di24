#!/usr/bin/env python3
"""
llm_fallback.py — NVIDIA NIM primär, Google Gemini als automatischer Fallback.

Auslöser für den Fallback: HTTP 404 (Modell nicht verfügbar), 429 (Rate Limit),
5xx (Serverfehler) sowie Timeouts/Netzwerkfehler. Bei Gemini werden zunächst
schnelle Modelle probiert, bei `--deep` zuerst die tiefen Modelle; wenn diese
nicht verfügbar sind, wechselt die Kette in die anderen.

Verwendung:
    python llm_fallback.py "Systemprompt" "Nutzerprompt" [--deep] [--json-out datei]
    python llm_fallback.py --selftest
    python llm_fallback.py --dry-run "Systemprompt" "Nutzerprompt"

Umgebungsvariablen:
    NVIDIA_API_KEY, GEMINI_API_KEY, optional NIM_MODEL

Kein API-Key wird ausgegeben oder protokolliert.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from typing import Any

NIM_URL = "https://integrate.api.nvidia.com/v1/chat/completions"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

NIM_MODEL = os.getenv("NIM_MODEL", "nvidia/llama-3.3-nemotron-super-49b-v1").strip()
GEMINI_FAST = ["gemini-3.8-flash", "gemini-3.5-flash-lite"]
GEMINI_DEEP = ["gemini-4-carbon", "gemini-4-neon", "gemini-3.1-pro"]
TIMEOUT_SECONDS = 90


class LLMError(RuntimeError):
    pass


def _post_json(url: str, headers: dict[str, str], payload: dict[str, Any]) -> tuple[int, dict]:
    """POST-JSON; gibt (http_status, body) zurück. 0 bedeutet Netzwerk-/Timeout-Fehler."""
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={**headers, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")[:500]
        return exc.code, {"error": {"message": body}}
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return 0, {"error": {"message": str(exc)}}


def _extract_nim(data: dict) -> str:
    return str(data["choices"][0]["message"]["content"]).strip()


def _extract_gemini(data: dict) -> str:
    parts = data["candidates"][0]["content"]["parts"]
    return "".join(part.get("text", "") for part in parts).strip()


def _call_nim(system_prompt: str, user_prompt: str, temperature: float, max_tokens: int):
    key = os.getenv("NVIDIA_API_KEY", "").strip()
    if not key:
        return None, None, "kein NVIDIA_API_KEY"
    status, data = _post_json(
        NIM_URL,
        {"Authorization": f"Bearer {key}"},
        {
            "model": NIM_MODEL,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
        },
    )
    if status == 200:
        try:
            return _extract_nim(data), NIM_MODEL, None
        except (KeyError, IndexError, TypeError) as exc:
            return None, None, f"NIM-Unexpected-Payload: {exc}"
    reason = data.get("error", {}).get("message", "") if isinstance(data, dict) else ""
    suffix = f": {reason[:200]}" if reason else ""
    return None, None, f"NIM HTTP {status}{suffix}"


def _call_gemini(
    system_prompt: str,
    user_prompt: str,
    models: list[str],
    temperature: float,
    max_tokens: int,
) -> tuple[str | None, str | None, str | None]:
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if not key:
        return None, None, "kein GEMINI_API_KEY"
    errors: list[str] = []
    for model in models:
        status, data = _post_json(
            GEMINI_URL.format(model=model),
            {},
            {
                "system_instruction": {"parts": [{"text": system_prompt}]},
                "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                "generationConfig": {
                    "temperature": temperature,
                    "maxOutputTokens": max_tokens,
                },
            },
        )
        if status == 200:
            try:
                return _extract_gemini(data), model, None
            except (KeyError, IndexError, TypeError) as exc:
                errors.append(f"{model}: unerwartetes Payload ({exc})")
                continue
        reason = data.get("error", {}).get("message", "") if isinstance(data, dict) else ""
        suffix = f": {reason[:200]}" if reason else ""
        errors.append(f"{model} HTTP {status}{suffix}")
    return None, None, " | ".join(errors) if errors else "kein Modell verfügbar"


def generate(
    system_prompt: str,
    user_prompt: str,
    temperature: float = 0.4,
    max_tokens: int = 3000,
    deep: bool = False,
) -> tuple[str, dict]:
    """Ruft NIM auf und weicht bei Fehlern auf Gemini aus. Rückgabe: (text, meta)."""
    content, model, error = _call_nim(system_prompt, user_prompt, temperature, max_tokens)
    if content:
        return content, {
            "provider": "nvidia_nim",
            "model": model,
            "fallback": False,
            "primary_error": None,
        }

    fast_chain = (GEMINI_DEEP + GEMINI_FAST) if deep else GEMINI_FAST
    content, model, gemini_error = _call_gemini(
        system_prompt, user_prompt, fast_chain, temperature, max_tokens
    )
    if content:
        return content, {
            "provider": "google_gemini",
            "model": model,
            "fallback": True,
            "primary_error": error,
        }

    raise LLMError(
        "Beide Backends fehlgeschlagen.\n"
        f"- NIM: {error}\n"
        f"- Gemini: {gemini_error}"
    )


def _selftest() -> int:
    problems: list[str] = []
    if not NIM_URL.startswith("https://"):
        problems.append("NIM-URL ist nicht https")
    if "]( " in NIM_URL or "]( " in GEMINI_URL:
        problems.append("Markdown-Link-Syntax in URL gefunden")
    for model in [NIM_MODEL, *GEMINI_FAST, *GEMINI_DEEP]:
        if not model.strip():
            problems.append(f"leeres Modell: {model!r}")
    print(f"NIM-Modell : {NIM_MODEL}")
    print(f"Gemini fast: {', '.join(GEMINI_FAST)}")
    print(f"Gemini deep: {', '.join(GEMINI_DEEP)}")
    print(f"NIM-Key    : {'gesetzt' if os.getenv('NVIDIA_API_KEY') else 'fehlt'}")
    print(f"Gemini-Key : {'gesetzt' if os.getenv('GEMINI_API_KEY') else 'fehlt'}")
    if problems:
        print("SELFTEST FEHLGESCHLAGEN: " + " | ".join(problems))
        return 1
    print("SELFTEST OK: URLs und Modelle syntaktisch in Ordnung.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="NIM primär, Gemini als Fallback.")
    parser.add_argument("system", nargs="?", help="Systemprompt")
    parser.add_argument("user", nargs="?", help="Nutzerprompt")
    parser.add_argument("--deep", action="store_true", help="tiefe Gemini-Modelle zuerst")
    parser.add_argument("--json-out", help="Metadaten (Provider/Modul/Fallback) als JSON speichern")
    parser.add_argument("--dry-run", action="store_true", help="nicht aufrufen, nur Plan anzeigen")
    parser.add_argument("--selftest", action="store_true", help="Konfiguration prüfen")
    args = parser.parse_args(argv)

    if args.selftest:
        return _selftest()
    if not args.system or not args.user:
        parser.error("system- und user-prompt sind erforderlich (oder --selftest/--dry-run)")

    if args.dry_run:
        chain = (GEMINI_DEEP + GEMINI_FAST) if args.deep else GEMINI_FAST
        print(f"Primär  : NIM {NIM_MODEL}")
        print(f"Fallback: Gemini {', '.join(chain)}")
        print("Dry-Run: kein HTTP-Request gesendet.")
        return 0

    try:
        text, meta = generate(args.system, args.user, deep=args.deep)
    except LLMError as exc:
        print(f"FEHLER: {exc}", file=sys.stderr)
        return 1

    print(text)
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as fh:
            json.dump(meta, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
