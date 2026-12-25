"""Text extraction from documents (PDF, Word, Excel/CSV, text)."""
from __future__ import annotations

import logging
from pathlib import Path

log = logging.getLogger(__name__)

TEXT_EXT = {".txt", ".md", ".csv", ".log", ".json", ".xml", ".html", ".htm"}
DOC_EXT = {".pdf", ".docx", ".xlsx", ".xlsm", ".xls"} | TEXT_EXT


class DocumentError(Exception):
    pass


def read_pdf(path: Path, max_pages: int = 40, ocr=None) -> str:
    import pymupdf as fitz
    try:
        doc = fitz.open(path)
    except Exception as exc:
        raise DocumentError(f"cannot open PDF ({exc})")
    if doc.needs_pass:
        raise DocumentError("PDF is password-protected")
    parts = []
    scanned_pages = []
    for i, page in enumerate(doc):
        if i >= max_pages:
            parts.append(f"[... {doc.page_count - max_pages} more pages not read]")
            break
        t = page.get_text("text").strip()
        if len(t) < 25:
            scanned_pages.append(i)
        parts.append(f"--- page {i + 1} ---\n{t}")
    if scanned_pages and ocr is not None:
        for i in scanned_pages[:10]:
            pix = doc[i].get_pixmap(dpi=170)
            try:
                text = ocr(pix.tobytes("png"))
            except Exception as exc:
                log.warning("OCR failed on %s page %d: %s", path.name, i + 1, exc)
                text = ""
            if text.strip():
                parts[i] = f"--- page {i + 1} (scanned, OCR) ---\n{text.strip()}"
    doc.close()
    return "\n".join(parts).strip()


def read_docx(path: Path) -> str:
    import docx
    try:
        d = docx.Document(str(path))
    except Exception as exc:
        raise DocumentError(f"cannot open Word document ({exc})")
    out = [p.text for p in d.paragraphs if p.text.strip()]
    for ti, table in enumerate(d.tables):
        out.append(f"--- table {ti + 1} ---")
        for row in table.rows:
            out.append(" | ".join(c.text.strip() for c in row.cells))
    return "\n".join(out)


def read_spreadsheet(path: Path, max_rows: int = 200) -> str:
    import pandas as pd
    try:
        if path.suffix.lower() == ".csv":
            sheets = {"csv": pd.read_csv(path)}
        else:
            sheets = pd.read_excel(path, sheet_name=None)
    except Exception as exc:
        raise DocumentError(f"cannot open spreadsheet ({exc})")
    out = []
    for name, df in sheets.items():
        out.append(f"--- sheet {name}: {len(df)} rows x {len(df.columns)} columns ---")
        out.append(df.head(max_rows).to_csv(index=False))
        if len(df) > max_rows:
            out.append(f"[... {len(df) - max_rows} more rows]")
    return "\n".join(out)


def read_text(path: Path, max_chars: int = 60_000, ocr=None) -> str:
    path = Path(path)
    if not path.exists():
        raise DocumentError("file not found")
    ext = path.suffix.lower()
    if ext == ".pdf":
        text = read_pdf(path, ocr=ocr)
    elif ext == ".docx":
        text = read_docx(path)
    elif ext in (".xlsx", ".xlsm", ".xls", ".csv"):
        text = read_spreadsheet(path)
    elif ext in TEXT_EXT:
        text = path.read_text(encoding="utf-8", errors="replace")
    elif ext == ".doc":
        raise DocumentError("old .doc format is not supported; save it as .docx")
    else:
        raise DocumentError(f"unsupported file type {ext or '(none)'}")
    if not text.strip():
        raise DocumentError("no readable text (the file may be damaged, empty, or a scan that OCR could not read)")
    if len(text) > max_chars:
        text = text[:max_chars] + f"\n[... truncated, {len(text) - max_chars} more characters]"
    return text
