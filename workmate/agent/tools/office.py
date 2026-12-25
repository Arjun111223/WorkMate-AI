"""Excel and Word generation."""
from __future__ import annotations

import json
import time
from pathlib import Path

from ..folders import resolve_path
from ..prompts import NO_INVENTION, UNTRUSTED_RULE, untrusted
from .base import Tool, ToolError, ToolResult
from .documents import parse_days, parse_number

S = "string"
NAVY = "0B1B2E"
CYAN = "1EC8FF"
LIGHT = "E6F6FD"
GREEN = "D1FAE5"
AMBER = "FEF3C7"
RED = "FEE2E2"


def _out_path(raw: str, ext: str) -> Path:
    p = resolve_path(raw)
    if p.suffix.lower() != ext:
        p = p.with_suffix(ext)
    return p


def _ow(key: str, ext: str):
    def check(ctx, a):
        p = _out_path(a[key], ext)
        return f"Overwrite the existing file?\n{p}" if p.exists() else None
    return check


def _style_header(ws, row: int, ncols: int):
    from openpyxl.styles import Alignment, Font, PatternFill
    for c in range(1, ncols + 1):
        cell = ws.cell(row=row, column=c)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor=NAVY)
        cell.alignment = Alignment(vertical="center", wrap_text=True)


def _autofit(ws, max_width: int = 60):
    from openpyxl.utils import get_column_letter
    widths: dict[int, int] = {}
    for row in ws.iter_rows():
        for cell in row:
            if cell.value is not None:
                longest = max(len(x) for x in str(cell.value).split("\n"))
                widths[cell.column] = max(widths.get(cell.column, 0), longest)
    for col, w in widths.items():
        ws.column_dimensions[get_column_letter(col)].width = min(max(10, w + 2), max_width)


def _title(ws, title: str, ncols: int):
    from openpyxl.styles import Font
    ws.cell(row=1, column=1, value=title).font = Font(bold=True, size=14, color=NAVY)
    ws.cell(row=2, column=1, value=f"Prepared by WorkMate on {time.strftime('%d %b %Y %H:%M')}").font = \
        Font(italic=True, color="6B7280")


def write_dataframe(df, path: Path, title: str = "") -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment
    wb = Workbook()
    ws = wb.active
    ws.title = "Data"
    start = 1
    if title:
        _title(ws, title, len(df.columns))
        start = 4
    for j, c in enumerate(df.columns, 1):
        ws.cell(row=start, column=j, value=str(c))
    _style_header(ws, start, len(df.columns))
    for i, row in enumerate(df.itertuples(index=False), start + 1):
        for j, v in enumerate(row, 1):
            try:
                if v != v:      # NaN
                    v = None
            except Exception:
                pass
            ws.cell(row=i, column=j, value=v).alignment = Alignment(vertical="top", wrap_text=True)
    ws.freeze_panes = ws.cell(row=start + 1, column=1)
    _autofit(ws)
    wb.save(path)


def create_excel(ctx, a):
    from openpyxl import Workbook
    from openpyxl.comments import Comment
    from openpyxl.styles import Alignment, Font, PatternFill
    path = _out_path(a["path"], ".xlsx")
    rows = a.get("records")
    if isinstance(rows, dict) and "records" in rows:
        rows = rows["records"]
    if not isinstance(rows, list) or not rows or not all(isinstance(r, dict) for r in rows):
        raise ToolError("records must be a non-empty list of rows (e.g. '@s2' from extract_fields)")
    title = a.get("title") or path.stem
    analysis = a.get("analysis") if isinstance(a.get("analysis"), dict) else None

    cols = []
    for r in rows:
        for k in r:
            if not k.startswith("_") and k not in cols:
                cols.append(k)
    if "Source file" in cols:                         # source column last
        cols.remove("Source file")
        cols.append("Source file")
    price_cols = [c for c in cols if any(w in c.lower() for w in ("price", "cost", "total", "amount"))]
    day_cols = [c for c in cols if any(w in c.lower() for w in ("delivery", "lead time"))]
    has_notes = any(r.get("_status", "ok") != "ok" or r.get("_unverified") for r in rows)
    numeric_cols = [f"{c} (number)" for c in price_cols] + [f"{c} (days)" for c in day_cols]
    header = cols + numeric_cols + (["Notes"] if has_notes else [])

    wb = Workbook()
    ws = wb.active
    ws.title = "Comparison"
    _title(ws, title, len(header))
    hr = 4
    for j, h in enumerate(header, 1):
        ws.cell(row=hr, column=j, value=h)
    _style_header(ws, hr, len(header))
    first_price = price_cols[0] if price_cols else None
    best_row, best_val = None, None
    for i, r in enumerate(rows, hr + 1):
        for j, c in enumerate(cols, 1):
            v = r.get(c)
            cell = ws.cell(row=i, column=j, value=v if v is not None else ("—" if r.get("_status") == "ok" else None))
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            if c in (r.get("_unverified") or []):
                cell.fill = PatternFill("solid", fgColor=AMBER)
                cell.comment = Comment("WorkMate could not find this exact value in the document text. Please check.",
                                       "WorkMate")
        j = len(cols)
        for c in price_cols:
            j += 1
            n = parse_number(r.get(c))
            cell = ws.cell(row=i, column=j, value=n)
            cell.number_format = "#,##0.00"
            if c == first_price and n is not None and r.get("_status", "ok") == "ok":
                if best_val is None or n < best_val:
                    best_val, best_row = n, i
        for c in day_cols:
            j += 1
            ws.cell(row=i, column=j, value=parse_days(r.get(c)))
        if has_notes:
            note = ""
            if r.get("_status") == "failed":
                note = f"Could not be processed: {r.get('_error')}"
            elif r.get("_status") == "not relevant":
                note = "Document does not look like the requested type"
            elif r.get("_unverified"):
                note = "Check highlighted values: " + ", ".join(r["_unverified"])
            ncell = ws.cell(row=i, column=len(header), value=note)
            if r.get("_status") == "failed":
                for jj in range(1, len(header) + 1):
                    ws.cell(row=i, column=jj).fill = PatternFill("solid", fgColor=RED)
            ncell.alignment = Alignment(wrap_text=True, vertical="top")
        if (i - hr) % 2 == 0:
            for jj in range(1, len(cols) + 1):
                c_ = ws.cell(row=i, column=jj)
                if c_.fill is None or c_.fill.fgColor.rgb in (None, "00000000"):
                    c_.fill = PatternFill("solid", fgColor=LIGHT)
    last = hr + len(rows)
    if best_row is not None and len([r for r in rows if r.get("_status", "ok") == "ok"]) > 1:
        for jj in range(1, len(cols) + 1):
            ws.cell(row=best_row, column=jj).fill = PatternFill("solid", fgColor=GREEN)
        ws.cell(row=last + 2, column=1, value=f"Green row: lowest {first_price}.").font = Font(italic=True)
    if price_cols:
        from openpyxl.utils import get_column_letter
        col_idx = len(cols) + 1
        L = get_column_letter(col_idx)
        base = last + 3
        for k, (label, fn) in enumerate((("Lowest", "MIN"), ("Highest", "MAX"), ("Average", "AVERAGE"))):
            ws.cell(row=base + k, column=col_idx - 1, value=f"{label} {first_price}").font = Font(bold=True)
            c_ = ws.cell(row=base + k, column=col_idx, value=f"={fn}({L}{hr + 1}:{L}{last})")
            c_.number_format = "#,##0.00"
    ws.freeze_panes = ws.cell(row=hr + 1, column=1)
    _autofit(ws)

    if analysis:
        wa = wb.create_sheet("Analysis")
        _title(wa, f"{title} — analysis", 2)
        r = 4
        for label, key in (("Summary", "summary"), ("Recommendation", "recommendation")):
            if analysis.get(key):
                wa.cell(row=r, column=1, value=label).font = Font(bold=True, color=NAVY)
                c_ = wa.cell(row=r, column=2, value=str(analysis[key]))
                c_.alignment = Alignment(wrap_text=True, vertical="top")
                r += 2
        if analysis.get("ranking"):
            wa.cell(row=r, column=1, value="Rank")
            wa.cell(row=r, column=2, value="Option")
            wa.cell(row=r, column=3, value="Reason")
            _style_header(wa, r, 3)
            for k, it in enumerate(analysis["ranking"], 1):
                wa.cell(row=r + k, column=1, value=k)
                wa.cell(row=r + k, column=2, value=str(it.get("name", "")) if isinstance(it, dict) else str(it))
                wa.cell(row=r + k, column=3, value=str(it.get("reason", "")) if isinstance(it, dict) else "")\
                    .alignment = Alignment(wrap_text=True)
            r += len(analysis["ranking"]) + 2
        for label, key in (("Calculated facts", "facts"), ("Observations", "observations"),
                           ("Values to double-check", "unverified")):
            items = analysis.get(key) or []
            if items:
                wa.cell(row=r, column=1, value=label).font = Font(bold=True, color=NAVY)
                for k, it in enumerate(items, 1):
                    wa.cell(row=r + k, column=2, value=f"• {it}").alignment = Alignment(wrap_text=True)
                r += len(items) + 2
        wa.column_dimensions["A"].width = 22
        wa.column_dimensions["B"].width = 70
        wa.column_dimensions["C"].width = 60

    src = wb.create_sheet("Sources")
    for j, h in enumerate(("File", "Status", "Location"), 1):
        src.cell(row=1, column=j, value=h)
    _style_header(src, 1, 3)
    for i, r in enumerate(rows, 2):
        src.cell(row=i, column=1, value=r.get("Source file"))
        src.cell(row=i, column=2, value=r.get("_status", "ok") if not r.get("_error") else f"{r.get('_status')}: {r['_error']}")
        src.cell(row=i, column=3, value=r.get("_path"))
    _autofit(src)

    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        wb.save(path)
    except PermissionError:
        raise ToolError(f"{path.name} is open in another program; close it and try again")
    ok_rows = len([r for r in rows if r.get("_status", "ok") == "ok"])
    return ToolResult(value=str(path), outputs=[str(path)],
                      summary=f"Created Excel workbook {path} with {len(rows)} row(s) ({ok_rows} complete)"
                      + (" and an Analysis sheet" if analysis else ""))


def _verify_excel(ctx, a, r):
    from openpyxl import load_workbook
    p = Path(r.value)
    if not p.exists() or p.stat().st_size == 0:
        return False, "workbook was not saved"
    wb = load_workbook(p)
    ws = wb["Comparison"] if "Comparison" in wb.sheetnames else wb.active
    data_rows = ws.max_row - 4
    rows = a.get("records") or []
    wb.close()
    if isinstance(rows, list) and data_rows < len(rows):
        return False, f"expected {len(rows)} rows, found {data_rows}"
    return True, f"workbook opens; {len(rows)} data row(s) present"


def _source_text(sources) -> str:
    if sources is None:
        return ""
    if not isinstance(sources, list):
        sources = [sources]
    chunks = []
    for s in sources:
        if isinstance(s, (dict, list)):
            def clean(x):
                if isinstance(x, dict):
                    return {k: clean(v) for k, v in x.items() if k not in ("_path",)}
                if isinstance(x, list):
                    return [clean(v) for v in x]
                return x
            chunks.append(json.dumps(clean(s), ensure_ascii=False, indent=1, default=str))
        else:
            chunks.append(str(s))
    return "\n\n".join(chunks)


def create_word_report(ctx, a):
    import docx
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt, RGBColor
    path = _out_path(a["path"], ".docx")
    title = a.get("title") or path.stem
    instructions = a.get("instructions") or "Write a professional summary report."
    data = _source_text(a.get("sources"))
    table_rows = a.get("table")
    if isinstance(table_rows, dict) and "records" in table_rows:
        table_rows = table_rows["records"]
    if not data.strip() and not table_rows:
        raise ToolError("no source data for the report (pass earlier results, e.g. ['@s2', '@s3'])")
    ctx.status("Writing the report...")
    msgs = [{"role": "system", "content": f"{UNTRUSTED_RULE}\n{NO_INVENTION}\nYou write concise, professional "
             "business reports from the provided data only. Mention data that could not be processed or that is "
             "flagged as unverified. Reply with JSON only: {\"summary\": str (2-4 sentences), \"sections\": "
             "[{\"heading\": str, \"paragraphs\": [str], \"bullets\": [str]}]} with 2-5 sections."},
            {"role": "user", "content": f"Report title: {title}\nInstructions: {instructions}\n\n"
             + untrusted(data or json.dumps(table_rows, default=str), "task results")}]
    draft = ctx.llm.chat_json(msgs, cancel=ctx.control.is_cancelled)
    if not isinstance(draft, dict) or not draft.get("sections"):
        raise ToolError("the AI service did not return a usable report draft")

    d = docx.Document()
    st = d.styles["Normal"]
    st.font.name = "Calibri"
    st.font.size = Pt(11)
    h = d.add_heading(title, level=0)
    for run in h.runs:
        run.font.color.rgb = RGBColor(0x0B, 0x1B, 0x2E)
    meta = d.add_paragraph(f"Prepared by WorkMate · {time.strftime('%d %B %Y')}")
    meta.runs[0].italic = True
    meta.alignment = WD_ALIGN_PARAGRAPH.LEFT
    if draft.get("summary"):
        d.add_heading("Summary", level=1)
        d.add_paragraph(str(draft["summary"]))
    for sec in draft["sections"]:
        if not isinstance(sec, dict):
            continue
        d.add_heading(str(sec.get("heading", "")), level=1)
        for ptxt in sec.get("paragraphs") or []:
            d.add_paragraph(str(ptxt))
        for b in sec.get("bullets") or []:
            d.add_paragraph(str(b), style="List Bullet")
    if isinstance(table_rows, list) and table_rows and all(isinstance(r, dict) for r in table_rows):
        cols = [k for k in table_rows[0] if not k.startswith("_")]
        d.add_heading("Data", level=1)
        t = d.add_table(rows=1, cols=len(cols))
        t.style = "Light Grid Accent 1"
        for j, c in enumerate(cols):
            t.rows[0].cells[j].text = str(c)
        for r in table_rows:
            cells = t.add_row().cells
            for j, c in enumerate(cols):
                v = r.get(c)
                cells[j].text = "" if v is None else str(v)
    files = []
    for s in (a.get("sources") or []) if isinstance(a.get("sources"), list) else [a.get("sources")]:
        if isinstance(s, list):
            files += [x.get("Source file") or x.get("file") for x in s if isinstance(x, dict)]
    files = [f for f in dict.fromkeys(files) if f]
    if files:
        d.add_heading("Sources", level=1)
        for f in files:
            d.add_paragraph(str(f), style="List Bullet")
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        d.save(str(path))
    except PermissionError:
        raise ToolError(f"{path.name} is open in another program; close it and try again")
    return ToolResult(value=str(path), outputs=[str(path)],
                      summary=f"Created Word report {path} ({len(draft['sections'])} sections)")


def _verify_word(ctx, a, r):
    import docx
    p = Path(r.value)
    if not p.exists() or p.stat().st_size == 0:
        return False, "document was not saved"
    d = docx.Document(str(p))
    paras = [x for x in d.paragraphs if x.text.strip()]
    if len(paras) < 3:
        return False, "document is nearly empty"
    return True, f"document opens; {len(paras)} paragraphs"


TOOLS = [
    Tool("create_excel", "Create a formatted Excel workbook from records (list of rows, e.g. '@s2'), with "
         "numeric columns for prices/delivery times, the lowest price highlighted, an optional Analysis sheet "
         "(analysis: '@sN' from compare_records) and a Sources sheet.",
         {"type": "object", "properties": {"path": {"type": S}, "records": {"type": "array", "items": {"type": "object"}},
                                           "title": {"type": S}, "analysis": {"type": "object"}},
          "required": ["path", "records"]},
         create_excel, "office", writes=("path",), sensitive=_ow("path", ".xlsx"), verify=_verify_excel,
         status="Creating your Excel report..."),
    Tool("create_word_report", "Create a professional Word report written from earlier results. sources: list of "
         "'@sN' references (extractions, comparisons, summaries). table: optional '@sN' rows to include as a table.",
         {"type": "object", "properties": {"path": {"type": S}, "title": {"type": S}, "instructions": {"type": S},
                                           "sources": {"type": "array", "items": {}},
                                           "table": {"type": "array", "items": {"type": "object"}}},
          "required": ["path", "sources"]},
         create_word_report, "office", writes=("path",), sensitive=_ow("path", ".docx"), verify=_verify_word,
         status="Writing your Word report..."),
]
