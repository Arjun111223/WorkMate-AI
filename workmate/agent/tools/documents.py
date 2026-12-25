"""Document intelligence: summarise, extract, compare, spreadsheet analysis."""
from __future__ import annotations

import json
import re
from pathlib import Path

from ..docread import DocumentError, read_text
from ..folders import resolve_path
from ..prompts import NO_INVENTION, UNTRUSTED_RULE, untrusted
from .base import Tool, ToolError, ToolResult

S = "string"


def _paths(ctx, value) -> list[Path]:
    if isinstance(value, str):
        value = [value]
    out = []
    for v in value or []:
        if isinstance(v, dict):
            v = v.get("path") or v.get("_path")
        if v:
            out.append(resolve_path(str(v)))
    if not out:
        raise ToolError("no documents were given")
    return out


def _doc_text(ctx, path: Path, limit: int = 40000) -> str:
    from .screen import ocr_png
    return read_text(path, max_chars=limit, ocr=ocr_png)


# ------------------------------------------------------------------ numbers
_NUM = re.compile(r"-?\d[\d,.\s]*\d|-?\d")


def parse_number(value) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value)
    m = _NUM.search(s.replace("\u00a0", " "))
    if not m:
        return None
    num = m.group(0).replace(" ", "")
    if "," in num and "." in num:
        if num.rfind(",") > num.rfind("."):          # 12.500,50
            num = num.replace(".", "").replace(",", ".")
        else:                                          # 12,500.50 / 1,25,000.50
            num = num.replace(",", "")
    elif "," in num:
        parts = num.split(",")
        num = num.replace(",", "") if all(len(p) in (2, 3) for p in parts[1:]) and len(parts[-1]) == 3 \
            else num.replace(",", ".")
    try:
        v = float(num)
    except ValueError:
        return None
    if re.search(r"\b(k)\b", s.lower()) and v < 10000:
        v *= 1000
    return v


def parse_days(value) -> float | None:
    if value is None:
        return None
    s = str(value).lower()
    n = parse_number(s)
    if n is None:
        return None
    if "week" in s or "wk" in s:
        return n * 7
    if "month" in s:
        return n * 30
    if "hour" in s:
        return n / 24
    return n


def _norm(s: str) -> str:
    return re.sub(r"[\s,]", "", s.lower())


def value_in_text(value, text: str) -> bool:
    """Is an extracted value actually supported by the document text?"""
    if value is None:
        return True
    v = str(value).strip()
    if not v:
        return True
    t = text.lower()
    tn = _norm(text)
    nums = re.findall(r"\d[\d,.]*\d|\d", v)
    if nums:
        if not all(_norm(n).rstrip(".") in tn or _norm(n).replace(".", "") in tn.replace(".", "") for n in nums):
            return False
        return True
    words = [w for w in re.findall(r"[a-z0-9]{3,}", v.lower())]
    if not words:
        return v.lower() in t
    hits = sum(1 for w in words if w in t)
    return hits / len(words) >= 0.6


# ------------------------------------------------------------------ tools
def summarize_documents(ctx, a):
    paths = _paths(ctx, a.get("paths"))
    focus = a.get("focus") or ""
    length = a.get("length") or "short"
    results, failures = [], []
    for i, p in enumerate(paths):
        ctx.control.checkpoint()
        ctx.status(f"Reading {p.name} ({i + 1}/{len(paths)})...")
        try:
            text = _doc_text(ctx, p)
        except DocumentError as exc:
            failures.append(f"{p.name}: {exc}")
            results.append({"path": str(p), "file": p.name, "summary": None, "error": str(exc)})
            continue
        msgs = [{"role": "system", "content": f"{UNTRUSTED_RULE}\n{NO_INVENTION}\nSummarise the document "
                 f"({'3-5 bullet points' if length == 'short' else 'a detailed summary with key facts'}). "
                 f"{'Focus on: ' + focus if focus else ''} Plain text."},
                {"role": "user", "content": untrusted(text, p.name)}]
        summary = ctx.llm.text(msgs, cancel=ctx.control.is_cancelled)
        results.append({"path": str(p), "file": p.name, "summary": summary, "error": None})
    ok = [r for r in results if r["summary"]]
    if not ok:
        raise ToolError("no document could be read: " + "; ".join(failures))
    txt = "\n\n".join(f"{r['file']}:\n{r['summary']}" for r in ok)
    if failures:
        txt += "\n\nCould not read: " + "; ".join(failures)
    return ToolResult(value=results, summary=txt)


def extract_fields(ctx, a):
    paths = _paths(ctx, a.get("paths"))
    fields = [f for f in (a.get("fields") or []) if str(f).strip()]
    if not fields:
        raise ToolError("no fields to extract were given")
    instructions = a.get("instructions") or ""
    from concurrent.futures import ThreadPoolExecutor
    done = [0]

    def one(p: Path) -> tuple[dict, str | None]:
        ctx.control.checkpoint()
        row, failure = _extract_one(ctx, p, fields, instructions)
        done[0] += 1
        ctx.status(f"Read {done[0]} of {len(paths)} documents...")
        return row, failure

    ctx.status(f"Reading {len(paths)} document(s)...")
    with ThreadPoolExecutor(max_workers=min(3, len(paths))) as pool:      # a few at a time: faster, still light
        results = list(pool.map(one, paths))
    rows = [r for r, _ in results]
    failures = [f for _, f in results if f]
    unverified_total = sum(len(r["_unverified"]) for r in rows)
    if all(r["_status"] == "failed" for r in rows):
        raise ToolError("no document could be processed: " + "; ".join(failures))
    lines = []
    for r in rows:
        if r["_status"] == "failed":
            lines.append(f"- {r['Source file']}: FAILED ({r['_error']})")
        else:
            vals = ", ".join(f"{f}: {r[f] if r[f] is not None else 'not stated'}" for f in fields)
            flag = f" [unverified: {', '.join(r['_unverified'])}]" if r["_unverified"] else ""
            nr = " [not relevant]" if r["_status"] == "not relevant" else ""
            lines.append(f"- {r['Source file']}: {vals}{flag}{nr}")
    head = f"Extracted {len(fields)} field(s) from {len(rows) - len(failures)} of {len(rows)} document(s)."
    if unverified_total:
        head += f" {unverified_total} value(s) could not be confirmed in the text and are flagged."
    return ToolResult(value=rows, summary=head + "\n" + "\n".join(lines))


def _extract_one(ctx, p: Path, fields: list, instructions: str) -> tuple[dict, str | None]:
    """Extract the fields from one document. Returns (row, failure text or None)."""
    row = {"Source file": p.name, "_path": str(p), "_status": "ok", "_error": "", "_unverified": []}
    try:
        text = _doc_text(ctx, p)
    except DocumentError as exc:
        row.update({f: None for f in fields}, _status="failed", _error=str(exc))
        return row, f"{p.name}: {exc}"
    schema = {f: "string or null" for f in fields}
    msgs = [{"role": "system", "content": f"{UNTRUSTED_RULE}\n{NO_INVENTION}\nExtract the requested fields "
             "from the document. Copy values as written (keep currency symbols and units). If a field is not "
             "stated, use null. For each non-null value give a short verbatim quote from the document as "
             "evidence. Reply with JSON only: {\"values\": {<field>: <value or null>}, \"evidence\": "
             "{<field>: <quote>}, \"relevant\": true|false (false if the document is not the kind requested)}."
             + (f"\nExtra instructions: {instructions}" if instructions else "")},
            {"role": "user", "content": f"Fields: {json.dumps(schema)}\n\n" + untrusted(text, p.name)}]
    try:
        data = ctx.llm.chat_json(msgs, cancel=ctx.control.is_cancelled)
    except Exception as exc:
        from ..control import Cancelled
        if ctx.control.cancelled:
            raise Cancelled()
        row.update({f: None for f in fields}, _status="failed", _error=f"AI extraction failed: {exc}")
        return row, f"{p.name}: AI extraction failed"
    values = data.get("values", data) if isinstance(data, dict) else {}
    if not isinstance(values, dict):
        values = {}
    for f in fields:
        v = values.get(f)
        if v is None:
            lf = f.lower()
            v = next((vv for kk, vv in values.items() if str(kk).lower() == lf), None)
        if isinstance(v, (list, dict)):
            v = json.dumps(v, ensure_ascii=False)
        v = None if v in ("", "null", "None", "N/A", "n/a") else v
        if v is not None and not value_in_text(v, text):
            row["_unverified"].append(f)
        row[f] = v
    if isinstance(data, dict) and data.get("relevant") is False:
        row["_status"] = "not relevant"
        row["_error"] = "document does not appear to be the requested kind"
    return row, None


def extract_items(ctx, a):
    paths = _paths(ctx, a.get("paths"))
    what = a.get("what") or "action items"
    cols = a.get("columns") or ["item", "owner", "due date", "status"]
    items, failures = [], []
    for i, p in enumerate(paths):
        ctx.control.checkpoint()
        ctx.status(f"Reading {p.name} ({i + 1}/{len(paths)})...")
        try:
            text = _doc_text(ctx, p)
        except DocumentError as exc:
            failures.append(f"{p.name}: {exc}")
            continue
        msgs = [{"role": "system", "content": f"{UNTRUSTED_RULE}\n{NO_INVENTION}\nList every {what} found in the "
                 f"document. Reply with JSON only: {{\"items\": [{{{', '.join(json.dumps(c) + ': string|null' for c in cols)}}}]}}. "
                 "Return an empty list if there are none."},
                {"role": "user", "content": untrusted(text, p.name)}]
        data = ctx.llm.chat_json(msgs, cancel=ctx.control.is_cancelled)
        for it in (data.get("items") if isinstance(data, dict) else data) or []:
            if isinstance(it, dict):
                row = {c: it.get(c) for c in cols}
                row["Source file"] = p.name
                items.append(row)
    if failures and not items and len(failures) == len(paths):
        raise ToolError("no document could be read: " + "; ".join(failures))
    text = f"Found {len(items)} {what} in {len(paths) - len(failures)} document(s)."
    if failures:
        text += " Could not read: " + "; ".join(failures)
    text += "\n" + "\n".join(f"- {r.get(cols[0])} ({r['Source file']})" for r in items[:40])
    return ToolResult(value=items, summary=text)


def _records(value) -> list[dict]:
    if isinstance(value, dict) and "records" in value:
        value = value["records"]
    if not isinstance(value, list) or not all(isinstance(r, dict) for r in value):
        raise ToolError("records must be a list of rows (pass the output of an extraction step, e.g. '@s2')")
    return value


def compare_records(ctx, a):
    rows = [r for r in _records(a.get("records")) if r.get("_status", "ok") == "ok"]
    if not rows:
        raise ToolError("there are no successfully extracted records to compare")
    criteria = a.get("criteria") or "price, specifications and delivery time"
    visible = [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows]
    name_key = next((k for k in visible[0] if any(w in k.lower() for w in ("vendor", "supplier", "company", "name"))),
                    "Source file")
    facts = []
    for key in visible[0]:
        lk = key.lower()
        if any(w in lk for w in ("price", "cost", "total", "amount")):
            nums = [(parse_number(r.get(key)), r.get(name_key)) for r in visible]
            nums = [(n, who) for n, who in nums if n is not None]
            if len(nums) >= 2:
                lo, hi = min(nums), max(nums)
                facts.append(f"Lowest {key}: {lo[1]} ({lo[0]:,.2f}); highest: {hi[1]} ({hi[0]:,.2f}); "
                             f"difference {hi[0] - lo[0]:,.2f}")
        if any(w in lk for w in ("delivery", "lead time", "lead-time")):
            days = [(parse_days(r.get(key)), r.get(name_key)) for r in visible]
            days = [(d, who) for d, who in days if d is not None]
            if len(days) >= 2:
                fast = min(days)
                facts.append(f"Fastest {key}: {fast[1]} (~{fast[0]:.0f} days)")
    unverified = [f"{r.get(name_key)}: {', '.join(r['_unverified'])}" for r in rows if r.get("_unverified")]
    msgs = [{"role": "system", "content": f"{UNTRUSTED_RULE}\n{NO_INVENTION}\nCompare the records for the user. "
             f"Criteria: {criteria}. Use the computed facts for numbers. Mention missing or unverified data. Reply "
             "with JSON only: {\"summary\": str, \"ranking\": [{\"name\": str, \"reason\": str}], "
             "\"recommendation\": str, \"observations\": [str]}"},
            {"role": "user", "content": "Computed facts:\n" + ("\n".join(facts) or "none") +
             ("\nUnverified values: " + "; ".join(unverified) if unverified else "") + "\n\n" +
             untrusted(json.dumps(visible, ensure_ascii=False, indent=1), "extracted records")}]
    analysis = ctx.llm.chat_json(msgs, cancel=ctx.control.is_cancelled)
    if not isinstance(analysis, dict):
        analysis = {"summary": str(analysis)}
    analysis["facts"] = facts
    analysis["unverified"] = unverified
    analysis["name_field"] = name_key
    text = (analysis.get("summary") or "") + "\n" + "\n".join(facts)
    if analysis.get("recommendation"):
        text += f"\nRecommendation: {analysis['recommendation']}"
    return ToolResult(value=analysis, summary=text.strip())


def read_spreadsheet(ctx, a):
    import pandas as pd
    p = resolve_path(a["path"])
    try:
        if p.suffix.lower() == ".csv":
            df = pd.read_csv(p)
        else:
            df = pd.read_excel(p, sheet_name=a.get("sheet") or 0)
    except Exception as exc:
        raise ToolError(f"cannot open {p.name}: {exc}")
    desc = []
    for c in df.columns:
        s = df[c]
        if pd.api.types.is_numeric_dtype(s):
            desc.append(f"{c}: numeric, sum={s.sum():,.2f}, mean={s.mean():,.2f}, min={s.min()}, max={s.max()}, "
                        f"empty={s.isna().sum()}")
        else:
            desc.append(f"{c}: text, {s.nunique()} distinct, empty={s.isna().sum()}")
    records = df.head(500).where(df.notna(), None).to_dict(orient="records")
    return ToolResult(value=records, summary=f"{p.name}: {len(df)} rows, {len(df.columns)} columns\n" +
                      "\n".join(desc) + "\nFirst rows:\n" + df.head(10).to_string(index=False)[:2500])


OPS_HELP = ("operations: list of objects, applied in order. Supported: {\"op\":\"drop_duplicates\"}, "
            "{\"op\":\"drop_empty_rows\"}, {\"op\":\"strip_whitespace\"}, {\"op\":\"sort\",\"by\":col,"
            "\"descending\":bool}, {\"op\":\"filter\",\"column\":col,\"operator\":\"==|!=|>|>=|<|<=|contains\","
            "\"value\":v}, {\"op\":\"keep_columns\",\"columns\":[...]}, {\"op\":\"rename\",\"columns\":{old:new}}, "
            "{\"op\":\"add_total_row\"}, {\"op\":\"group_sum\",\"by\":col,\"columns\":[...]}, "
            "{\"op\":\"add_column\",\"name\":n,\"left\":col,\"operator\":\"+|-|*|/\",\"right\":col_or_number}")


def transform_spreadsheet(ctx, a):
    import pandas as pd
    src = resolve_path(a["path"])
    out = resolve_path(a["output_path"])
    try:
        df = pd.read_csv(src) if src.suffix.lower() == ".csv" else pd.read_excel(src, sheet_name=a.get("sheet") or 0)
    except Exception as exc:
        raise ToolError(f"cannot open {src.name}: {exc}")
    log = []
    for op in a.get("operations") or []:
        ctx.control.checkpoint()
        kind = op.get("op")
        if kind == "drop_duplicates":
            n = len(df)
            df = df.drop_duplicates()
            log.append(f"removed {n - len(df)} duplicate rows")
        elif kind == "drop_empty_rows":
            n = len(df)
            df = df.dropna(how="all")
            log.append(f"removed {n - len(df)} empty rows")
        elif kind == "strip_whitespace":
            for c in df.select_dtypes(include="object"):
                df[c] = df[c].astype(str).str.strip().replace({"nan": None})
            log.append("trimmed spaces")
        elif kind == "sort":
            df = df.sort_values(op["by"], ascending=not op.get("descending", False))
            log.append(f"sorted by {op['by']}")
        elif kind == "filter":
            c, o, v = op["column"], op.get("operator", "=="), op.get("value")
            s = df[c]
            mask = {"==": s == v, "!=": s != v, ">": s > v, ">=": s >= v, "<": s < v, "<=": s <= v}.get(o)
            if o == "contains":
                mask = s.astype(str).str.contains(str(v), case=False, na=False)
            if mask is None:
                raise ToolError(f"unknown filter operator {o}")
            df = df[mask]
            log.append(f"kept rows where {c} {o} {v} ({len(df)} rows)")
        elif kind == "keep_columns":
            df = df[[c for c in op["columns"] if c in df.columns]]
            log.append("kept selected columns")
        elif kind == "rename":
            df = df.rename(columns=op["columns"])
            log.append("renamed columns")
        elif kind == "group_sum":
            df = df.groupby(op["by"], as_index=False)[op["columns"]].sum()
            log.append(f"grouped by {op['by']}")
        elif kind == "add_column":
            left = df[op["left"]]
            right = df[op["right"]] if op["right"] in df.columns else float(op["right"])
            o = op["operator"]
            df[op["name"]] = {"+": left + right, "-": left - right, "*": left * right,
                              "/": left / right}[o]
            log.append(f"added column {op['name']}")
        elif kind == "add_total_row":
            total = {c: df[c].sum() if pd.api.types.is_numeric_dtype(df[c]) else "" for c in df.columns}
            total[df.columns[0]] = "Total"
            df = pd.concat([df, pd.DataFrame([total])], ignore_index=True)
            log.append("added total row")
        else:
            raise ToolError(f"unsupported operation {kind}")
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.suffix.lower() == ".csv":
        df.to_csv(out, index=False)
    else:
        from .office import write_dataframe
        write_dataframe(df, out, title=a.get("title") or out.stem)
    return ToolResult(value=str(out), summary=f"Saved {out.name} ({len(df)} rows): " + "; ".join(log),
                      outputs=[str(out)])


def _verify_sheet(ctx, a, r):
    p = Path(r.value)
    if not p.exists():
        return False, "output file missing"
    if p.suffix.lower() == ".csv":
        return p.stat().st_size > 0, "csv written"
    from openpyxl import load_workbook
    wb = load_workbook(p, read_only=True)
    ok = wb.active.max_row >= 1
    wb.close()
    return ok, "workbook opens"


def _ow(ctx, a):
    p = resolve_path(a["output_path"])
    return f"Overwrite the existing file?\n{p}" if p.exists() else None


TOOLS = [
    Tool("summarize_documents", "Summarise one or more documents (PDF/Word/Excel/text). paths: list of files or '@sN'.",
         {"type": "object", "properties": {"paths": {"type": "array", "items": {"type": S}},
                                           "focus": {"type": S}, "length": {"type": S, "enum": ["short", "detailed"]}},
          "required": ["paths"]},
         summarize_documents, "documents", reads=("paths",), status="Reading and summarising documents..."),
    Tool("extract_fields", "Extract named fields from each document into a table (one row per document), e.g. "
         "fields ['Vendor name','Total price','Currency','Specifications','Delivery time']. Missing values stay "
         "empty and values not found in the text are flagged.",
         {"type": "object", "properties": {"paths": {"type": "array", "items": {"type": S}},
                                           "fields": {"type": "array", "items": {"type": S}},
                                           "instructions": {"type": S}},
          "required": ["paths", "fields"]},
         extract_fields, "documents", reads=("paths",), status="Extracting information from documents..."),
    Tool("extract_items", "List repeated items found in documents (e.g. 'pending tasks', 'action items', "
         "'deadlines') with chosen columns.",
         {"type": "object", "properties": {"paths": {"type": "array", "items": {"type": S}}, "what": {"type": S},
                                           "columns": {"type": "array", "items": {"type": S}}},
          "required": ["paths", "what"]},
         extract_items, "documents", reads=("paths",), status="Finding items in the documents..."),
    Tool("compare_records", "Compare extracted records (e.g. vendor quotations) and produce an analysis with "
         "ranking and recommendation. records: '@sN' from extract_fields.",
         {"type": "object", "properties": {"records": {"type": "array", "items": {"type": "object"}},
                                           "criteria": {"type": S}},
          "required": ["records"]},
         compare_records, "analysis", status="Comparing the options..."),
    Tool("read_spreadsheet", "Read an Excel/CSV file: columns, statistics and rows.",
         {"type": "object", "properties": {"path": {"type": S}, "sheet": {"type": S}}, "required": ["path"]},
         read_spreadsheet, "documents", reads=("path",), status="Reading the spreadsheet..."),
    Tool("transform_spreadsheet", "Clean / calculate on a spreadsheet and save the result as a new file. " + OPS_HELP,
         {"type": "object", "properties": {"path": {"type": S}, "output_path": {"type": S}, "sheet": {"type": S},
                                           "operations": {"type": "array", "items": {"type": "object"}},
                                           "title": {"type": S}},
          "required": ["path", "output_path", "operations"]},
         transform_spreadsheet, "documents", reads=("path",), writes=("output_path",), sensitive=_ow,
         verify=_verify_sheet, status="Processing the spreadsheet..."),
]
