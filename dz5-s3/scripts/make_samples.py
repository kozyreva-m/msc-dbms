#!/usr/bin/env python3
"""Генерирует тестовые файлы в samples/: три версии contract.pdf, big.pdf (~50 МБ),
invoice.pdf для проверки событий и public/example.txt."""
import os
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "samples"
BIG_SIZE = 50 * 1024 * 1024


def pdf(lines, padding=0):
    """Одностраничный PDF с корректной таблицей xref, его читает pdftotext."""
    text = " ".join(f"({line}) Tj 0 -16 Td" for line in lines)
    stream = f"BT /F1 12 Tf 72 720 Td {text} ET".encode()
    objects = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Contents 4 0 R"
        b"/Resources<</Font<</F1 5 0 R>>>>>>",
        b"<</Length " + str(len(stream)).encode() + b">>stream\n" + stream + b"\nendstream",
        b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
    ]
    if padding:
        blob = os.urandom(padding)
        objects.append(b"<</Length " + str(len(blob)).encode() + b">>stream\n" + blob + b"\nendstream")

    body = b"%PDF-1.4\n"
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(body))
        body += f"{i} 0 obj".encode() + obj + b"endobj\n"
    xref = len(body)
    body += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    body += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    body += f"trailer<</Size {len(objects) + 1}/Root 1 0 R>>\nstartxref\n{xref}\n%%EOF\n".encode()
    return body


def main():
    OUT.mkdir(exist_ok=True)
    for v in range(1, 5):
        (OUT / f"contract_v{v}.pdf").write_bytes(
            pdf([f"Contract No 12345, revision {v}", "Party A: DocVault", "Party B: user-12345"]))
    (OUT / "invoice.pdf").write_bytes(pdf(["Invoice No 77", "Total: 1000 RUB"]))
    (OUT / "big.pdf").write_bytes(pdf(["Big scanned archive"], padding=BIG_SIZE))
    (OUT / "example.txt").write_text("Hello from DocVault public area\n")
    for f in sorted(OUT.iterdir()):
        print(f"{f.name}: {f.stat().st_size} bytes")


if __name__ == "__main__":
    main()
