#!/usr/bin/env python3
"""
build_pdf.py — erzeugt aus produkt_final.md ein PDF (nur Standard-Bibliotheken).

Keine externen Abhängigkeiten. Umgang mit Überschriften, Absätzen, Aufzählungen und
Zeilenumbruch; Umlaute werden korrekt ausgegeben (latin-1 im PDF-Stream).
"""

from __future__ import annotations

import sys
from pathlib import Path

PAGE_WIDTH, PAGE_HEIGHT = 595.28, 841.89
MARGIN = 50.0
BODY_SIZE = 9.5
LEADING = 12.5
MAX_CHARS = 98


def pdf_text(text: str) -> str:
    replacements = {
        "—": "-", "–": "-", "“": '"', "”": '"', "‘": "'", "’": "'",
        "«": '"', "»": '"',
    }
    for old, new in replacements.items():
        text = text.replace(old, new)
    text = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    return text.encode("latin-1", "replace").decode("latin-1")


class PdfDocument:
    def __init__(self) -> None:
        self.pages: list[list[str]] = [[]]
        self.y = PAGE_HEIGHT - MARGIN

    def _ensure(self, needed: float) -> None:
        if self.y - needed < MARGIN:
            self.pages.append([])
            self.y = PAGE_HEIGHT - MARGIN

    def line(self, text: str, size: float = BODY_SIZE, bold: bool = False, leading: float | None = None) -> None:
        leading = leading or size + 3
        self._ensure(leading + 6)
        font = "F2" if bold else "F1"
        self.pages[-1].append(
            f"BT /{font} {size:.1f} Tf 14 {self.y:.2f} Td ({pdf_text(text)}) Tj ET"
        )
        self.y -= leading

    def para(self, text: str, size: float = BODY_SIZE) -> None:
        words = text.split()
        if not words:
            self.y -= 6
            return
        line = ""
        for word in words:
            candidate = f"{line} {word}".strip()
            if len(candidate) > MAX_CHARS and line:
                self.line(line, size)
                line = word
            else:
                line = candidate
        if line:
            self.line(line, size)
        self.y -= 4

    def blank(self, amount: float = 6.0) -> None:
        self._ensure(amount + 4)
        self.y -= amount


def build_pdf(markdown_path: Path, output_path: Path) -> int:
    lines = markdown_path.read_text(encoding="utf-8").splitlines()
    doc = PdfDocument()

    i = 0
    while i < len(lines):
        raw = lines[i].rstrip()
        if not raw.strip():
            doc.blank()
            i += 1
            continue

        if raw.startswith("# "):
            doc.blank(8)
            doc.line(raw[2:], size=18, bold=True, leading=22)
        elif raw.startswith("## "):
            doc.blank(10)
            doc.line(raw[3:], size=14, bold=True, leading=18)
        elif raw.startswith("### "):
            doc.blank(8)
            doc.line(raw[4:], size=11.5, bold=True, leading=15)
        elif raw.startswith("- "):
            doc.para("• " + raw[2:].strip())
        else:
            doc.para(raw.strip())
        i += 1

    objects: dict[int, bytes] = {}
    page_ids = [3 + 2 * idx for idx in range(len(doc.pages))]
    content_ids = [4 + 2 * idx for idx in range(len(doc.pages))]

    objects[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[2] = f"<< /Type /Pages /Kids [{kids}] /Count {len(doc.pages)} >>".encode("ascii")

    for idx, stream_lines in enumerate(doc.pages):
        data = ("\n".join(stream_lines) + "\n").encode("latin-1", "replace")
        objects[page_ids[idx]] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_WIDTH:.2f} {PAGE_HEIGHT:.2f}] "
            f"/Resources << /Font << /F1 100 0 R /F2 101 0 R >> >> /Contents {content_ids[idx]} 0 R >>"
        ).encode("ascii")
        objects[content_ids[idx]] = f"<< /Length {len(data)} >>\nstream\n".encode("ascii") + data + b"\nendstream"

    objects[100] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"
    objects[101] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>"

    out = bytearray(b"%PDF-1.4\n")
    offsets: dict[int, int] = {}
    for num in sorted(objects):
        offsets[num] = len(out)
        out += f"{num} 0 obj\n".encode("ascii") + objects[num] + b"\nendobj\n"

    xref_pos = len(out)
    max_id = max(objects)
    out += f"xref\n0 {max_id + 1}\n".encode("ascii")
    out += b"0000000000 65535 f \n"
    for num in range(1, max_id + 1):
        out += f"{offsets.get(num, 0):010d} 00000 n \n".encode("ascii")
    out += (
        f"trailer\n<< /Size {max_id + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n"
    ).encode("ascii")

    output_path.write_bytes(bytes(out))
    return len(doc.pages)


def main(argv: list[str]) -> int:
    md = Path(argv[1]) if len(argv) > 1 else Path(__file__).with_name("produkt_final.md")
    out_path = Path(argv[2]) if len(argv) > 2 else md.with_suffix(".pdf")
    if not md.exists():
        print(f"Quelle fehlt: {md}", file=sys.stderr)
        return 1
    pages = build_pdf(md, out_path)
    print(f"PDF erzeugt: {out_path} ({pages} Seiten, {out_path.stat().st_size} Bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
