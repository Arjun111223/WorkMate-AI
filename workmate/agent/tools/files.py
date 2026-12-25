"""File and folder tools."""
from __future__ import annotations

import fnmatch
import os
import re
import time
import shutil
from pathlib import Path

from ..docread import DOC_EXT, DocumentError, read_text
from ..folders import resolve_path
from .base import Tool, ToolError, ToolResult

CATEGORIES = {
    "Documents": {".pdf", ".doc", ".docx", ".txt", ".rtf", ".odt", ".md", ".pptx", ".ppt"},
    "Spreadsheets": {".xlsx", ".xls", ".xlsm", ".csv", ".ods"},
    "Images": {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".svg", ".webp", ".heic", ".tif", ".tiff"},
    "Audio": {".mp3", ".wav", ".m4a", ".flac", ".aac", ".ogg"},
    "Video": {".mp4", ".mov", ".avi", ".mkv", ".wmv", ".webm"},
    "Archives": {".zip", ".rar", ".7z", ".tar", ".gz"},
    "Installers": {".exe", ".msi"},
    "Code": {".py", ".js", ".ts", ".html", ".css", ".json", ".xml", ".java", ".c", ".cpp", ".cs"},
}


def P(args: dict, key: str) -> Path:
    raw = args.get(key)
    if isinstance(raw, (list, tuple)):
        items = [x for x in raw if x]
        if len(items) == 1:
            raw = items[0]
        else:
            names = ", ".join(Path(str(x)).name for x in items[:6])
            raise ToolError(f"'{key}' must be ONE path, but {len(items)} were given ({names}). "
                            f"Choose one, e.g. '@sN[0]' for the first result.")
    if isinstance(raw, dict):
        raw = raw.get("path") or raw.get("_path")
    try:
        return resolve_path(raw)
    except (KeyError, ValueError, TypeError) as exc:
        raise ToolError(f"invalid path for {key}: {exc}")


def _squash(text: str) -> str:
    """'FDS.plag.pdf' and 'fds plag' both become 'fdsplag' so names match however they're typed."""
    return re.sub(r"[^0-9a-z]", "", str(text).lower().removesuffix(".pdf"))


def _human(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def _overwrite_check(*keys: str):
    def check(ctx, args):
        for k in keys:
            if args.get(k):
                p = resolve_path(args[k])
                if p.exists() and p.is_file():
                    return f"Overwrite the existing file?\n{p}"
        return None
    return check


# ----------------------------------------------------------------------------
def find_files(ctx, a):
    folder = P(a, "folder")
    if not folder.is_dir():
        raise ToolError(f"folder not found: {folder}")
    exts = {e.lower() if e.startswith(".") else "." + e.lower() for e in (a.get("extensions") or [])}
    names = [n.lower() for n in (a.get("name_contains") or [])]
    pattern = a.get("pattern") or "*"
    keywords = [k.lower() for k in (a.get("content_keywords") or [])]
    recursive = a.get("recursive", False)
    limit = a.get("max_results") or 200
    it = folder.rglob("*") if recursive else folder.glob("*")
    found, scanned = [], 0
    for p in it:
        ctx.control.checkpoint()
        if not p.is_file() or p.name.startswith("~$"):
            continue
        scanned += 1
        if exts and p.suffix.lower() not in exts:
            continue
        if not fnmatch.fnmatch(p.name.lower(), pattern.lower()):
            continue
        lname = p.name.lower()
        sname = _squash(p.name)
        name_hit = any(n in lname or (_squash(n) and _squash(n) in sname) for n in names) or \
            any(k in lname or (_squash(k) and _squash(k) in sname) for k in keywords)
        if keywords and not name_hit:
            # match on document text (name OR content)
            if p.suffix.lower() not in DOC_EXT:
                continue
            try:
                text = read_text(p, max_chars=8000).lower()
            except DocumentError:
                continue
            if not any(k in text for k in keywords):
                continue
        elif names and not name_hit:
            continue
        found.append(str(p))
        if len(found) >= limit:
            break
    found.sort()
    ctx.db.touch_folder(str(folder))
    if not found:
        return ToolResult(value=[], summary=f"No matching files in {folder} ({scanned} files checked).")
    listing = ", ".join(Path(f).name for f in found[:25]) + (" …" if len(found) > 25 else "")
    return ToolResult(value=found, summary=f"Found {len(found)} file(s) in {folder}: {listing}")


def list_folder(ctx, a):
    folder = P(a, "folder")
    if not folder.is_dir():
        raise ToolError(f"folder not found: {folder}")
    entries = []
    for p in sorted(folder.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))[:300]:
        try:
            entries.append({"name": p.name, "type": "folder" if p.is_dir() else p.suffix.lower() or "file",
                            "size": None if p.is_dir() else p.stat().st_size, "path": str(p)})
        except OSError:
            continue
    ctx.db.touch_folder(str(folder))
    lines = [f"{e['name']}{'/' if e['type'] == 'folder' else ''}" + ("" if e["size"] is None else f" ({_human(e['size'])})")
             for e in entries[:60]]
    return ToolResult(value=entries, summary=f"{folder} contains {len(entries)} item(s):\n" + "\n".join(lines))


def read_document(ctx, a):
    path = P(a, "path")
    from .screen import ocr_png
    try:
        text = read_text(path, max_chars=a.get("max_chars") or 20000, ocr=ocr_png)
    except DocumentError as exc:
        raise ToolError(f"{path.name}: {exc}")
    return ToolResult(value=text, summary=f"Read {path.name} ({len(text)} characters):\n{text[:1500]}")


def write_text_file(ctx, a):
    path = P(a, "path")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(a.get("content") or "", encoding="utf-8")
    return ToolResult(value=str(path), summary=f"Saved {path}", outputs=[str(path)])


def _verify_exists(ctx, a, r):
    p = Path(r.value if isinstance(r.value, str) else a.get("path", ""))
    if p.exists() and (p.is_dir() or p.stat().st_size > 0):
        return True, "file exists"
    return False, f"{p} was not created"


def _unique(dest: Path) -> Path:
    if not dest.exists():
        return dest
    i = 2
    while True:
        cand = dest.with_name(f"{dest.stem} ({i}){dest.suffix}")
        if not cand.exists():
            return cand
        i += 1


def copy_file(ctx, a):
    src, dest = P(a, "source"), P(a, "destination")
    if not src.exists():
        raise ToolError(f"not found: {src}")
    if dest.is_dir():
        dest = dest / src.name
    dest.parent.mkdir(parents=True, exist_ok=True)
    (shutil.copytree if src.is_dir() else shutil.copy2)(src, dest)
    return ToolResult(value=str(dest), summary=f"Copied {src.name} to {dest}", outputs=[str(dest)])


def move_file(ctx, a):
    src, dest = P(a, "source"), P(a, "destination")
    if not src.exists():
        raise ToolError(f"not found: {src}")
    if dest.is_dir():
        dest = dest / src.name
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dest))
    return ToolResult(value=str(dest), summary=f"Moved {src.name} to {dest}")


def rename_file(ctx, a):
    src = P(a, "path")
    new = a["new_name"].strip()
    if any(c in new for c in '\\/:*?"<>|'):
        raise ToolError("the new name contains characters Windows does not allow")
    dest = src.with_name(new)
    if dest.exists():
        raise ToolError(f"{new} already exists")
    src.rename(dest)
    return ToolResult(value=str(dest), summary=f"Renamed {src.name} to {new}")


def delete_file(ctx, a):
    from send2trash import send2trash
    p = P(a, "path")
    if not p.exists():
        raise ToolError(f"not found: {p}")
    send2trash(str(p))
    return ToolResult(value=str(p), summary=f"Moved {p.name} to the Recycle Bin")


def create_folder(ctx, a):
    p = P(a, "path")
    p.mkdir(parents=True, exist_ok=True)
    return ToolResult(value=str(p), summary=f"Folder ready: {p}")


def _organize_plan(folder: Path) -> list[tuple[Path, Path]]:
    moves = []
    for p in sorted(folder.iterdir()):
        if not p.is_file() or p.name.startswith(("~$", ".")) or p.name.lower() == "desktop.ini":
            continue
        cat = next((c for c, exts in CATEGORIES.items() if p.suffix.lower() in exts), "Other")
        moves.append((p, folder / cat / p.name))
    return moves


def _organize_sensitive(ctx, a):
    folder = resolve_path(a["folder"])
    if not folder.is_dir():
        return None
    moves = _organize_plan(folder)
    if not moves:
        return None
    counts: dict[str, int] = {}
    for _, d in moves:
        counts[d.parent.name] = counts.get(d.parent.name, 0) + 1
    lines = "\n".join(f"  • {n} file(s) → {c}\\" for c, n in sorted(counts.items()))
    return f"Move {len(moves)} file(s) in {folder} into sub-folders by type:\n{lines}\n\nNo file is deleted or overwritten."


def organize_folder(ctx, a):
    folder = P(a, "folder")
    if not folder.is_dir():
        raise ToolError(f"folder not found: {folder}")
    moves = _organize_plan(folder)
    done = []
    for src, dest in moves:
        ctx.control.checkpoint()
        dest.parent.mkdir(exist_ok=True)
        final = _unique(dest)
        shutil.move(str(src), str(final))
        done.append((src.name, final.parent.name))
    by = {}
    for _, c in done:
        by[c] = by.get(c, 0) + 1
    return ToolResult(value=[{"file": n, "category": c} for n, c in done],
                      summary=f"Organised {len(done)} file(s): " + ", ".join(f"{c} {n}" for c, n in sorted(by.items())))


def _verify_organized(ctx, a, r):
    folder = resolve_path(a["folder"])
    left = [p for p in folder.iterdir() if p.is_file() and not p.name.startswith(("~$", ".")) and
            p.name.lower() != "desktop.ini"]
    return (not left, "all files sorted" if not left else f"{len(left)} file(s) still unsorted")


MAX_OPEN = 10
BLOCKED_OPEN = (".exe", ".bat", ".cmd", ".ps1", ".vbs", ".msi", ".js", ".lnk", ".com", ".scr", ".hta", ".reg")


def _open_list(a) -> list[Path]:
    raw = a.get("path")
    items = raw if isinstance(raw, (list, tuple)) else [raw]
    out = []
    for x in items:
        if isinstance(x, dict):
            x = x.get("path") or x.get("_path")
        if x:
            try:
                out.append(resolve_path(str(x)))
            except ValueError as exc:
                raise ToolError(f"invalid path: {exc}")
    if not out:
        raise ToolError("no file or folder to open was given")
    return out


def _open_sensitive(ctx, a):
    paths = _open_list(a)
    if len(paths) > 3:
        shown = "\n".join(f"  • {p.name}" for p in paths[:MAX_OPEN])
        more = f"\n  … and {len(paths) - MAX_OPEN} more (not opened)" if len(paths) > MAX_OPEN else ""
        return f"Open {min(len(paths), MAX_OPEN)} files at once?\n{shown}{more}"
    return None


def open_path(ctx, a):
    paths = _open_list(a)
    opened, problems = [], []
    for p in paths[:MAX_OPEN]:
        ctx.control.checkpoint()
        if not p.exists():
            problems.append(f"{p.name}: not found")
            continue
        if p.suffix.lower() in BLOCKED_OPEN:
            problems.append(f"{p.name}: WorkMate does not run programs or scripts")
            continue
        os.startfile(str(p))  # noqa: S606 - documents / folders only (checked above)
        opened.append(p)
        time.sleep(0.3)
    if not opened:
        raise ToolError("nothing could be opened: " + "; ".join(problems))
    text = "Opened " + ", ".join(p.name for p in opened)
    if problems:
        text += ". Not opened: " + "; ".join(problems)
    if len(paths) > MAX_OPEN:
        text += f". {len(paths) - MAX_OPEN} more were not opened (limit {MAX_OPEN} at a time)"
    return ToolResult(value=[str(p) for p in opened], summary=text)


# ----------------------------------------------------------------------------
S = "string"
TOOLS = [
    Tool("find_files", "Find files in a folder by extension, name and/or text content. Folder may be a path or "
         "a known folder name like 'Downloads', 'Documents', 'Desktop'. Returns a list of file paths.",
         {"type": "object", "properties": {
             "folder": {"type": S},
             "extensions": {"type": "array", "items": {"type": S}, "description": "e.g. ['.pdf']"},
             "name_contains": {"type": "array", "items": {"type": S},
                               "description": "match if the file name contains any of these"},
             "content_keywords": {"type": "array", "items": {"type": S},
                                  "description": "match documents whose name OR text contains any keyword"},
             "pattern": {"type": S, "description": "wildcard such as 'report*'"},
             "recursive": {"type": "boolean"}, "max_results": {"type": "integer"}},
          "required": ["folder"]},
         find_files, "files", reads=("folder",), status="Finding the required files..."),
    Tool("list_folder", "List the files and sub-folders of a folder.",
         {"type": "object", "properties": {"folder": {"type": S}}, "required": ["folder"]},
         list_folder, "files", reads=("folder",), status="Looking through the folder..."),
    Tool("read_document", "Read the text of a PDF, Word, Excel, CSV or text file.",
         {"type": "object", "properties": {"path": {"type": S}, "max_chars": {"type": "integer"}},
          "required": ["path"]},
         read_document, "files", reads=("path",), status="Reading the document..."),
    Tool("write_text_file", "Save plain text to a .txt/.md/.csv file.",
         {"type": "object", "properties": {"path": {"type": S}, "content": {"type": S}},
          "required": ["path", "content"]},
         write_text_file, "files", writes=("path",), sensitive=_overwrite_check("path"),
         verify=_verify_exists, status="Saving the file..."),
    Tool("copy_file", "Copy a file or folder to a destination folder or path.",
         {"type": "object", "properties": {"source": {"type": S}, "destination": {"type": S}},
          "required": ["source", "destination"]},
         copy_file, "files", reads=("source",), writes=("destination",),
         sensitive=_overwrite_check("destination"), verify=_verify_exists, status="Copying files..."),
    Tool("move_file", "Move a file to another folder or path.",
         {"type": "object", "properties": {"source": {"type": S}, "destination": {"type": S}},
          "required": ["source", "destination"]},
         move_file, "files", reads=("source",), writes=("source", "destination"),
         sensitive=_overwrite_check("destination"), verify=_verify_exists, status="Moving files..."),
    Tool("rename_file", "Rename a file (new_name is just the file name).",
         {"type": "object", "properties": {"path": {"type": S}, "new_name": {"type": S}},
          "required": ["path", "new_name"]},
         rename_file, "files", writes=("path",), verify=_verify_exists, status="Renaming..."),
    Tool("delete_file", "Move a file or folder to the Recycle Bin (always asks the user first).",
         {"type": "object", "properties": {"path": {"type": S}}, "required": ["path"]},
         delete_file, "files", writes=("path",),
         sensitive=lambda ctx, a: f"Delete this item (it goes to the Recycle Bin)?\n{resolve_path(a['path'])}",
         status="Deleting..."),
    Tool("create_folder", "Create a folder (and parents).",
         {"type": "object", "properties": {"path": {"type": S}}, "required": ["path"]},
         create_folder, "files", writes=("path",), verify=_verify_exists, status="Creating the folder..."),
    Tool("organize_folder", "Sort the files directly inside a folder into sub-folders by file type "
         "(Documents, Spreadsheets, Images, ...). Never deletes or overwrites; shows a preview for approval.",
         {"type": "object", "properties": {"folder": {"type": S}}, "required": ["folder"]},
         organize_folder, "files", reads=("folder",), writes=("folder",), sensitive=_organize_sensitive,
         verify=_verify_organized, status="Organising files by type..."),
    Tool("open_path", "Open a document or folder in its default application so the user can see it. path: one "
         "path, or a list of paths (e.g. '@s1' to open everything found, '@s1[0]' for just the first).",
         {"type": "object", "properties": {"path": {"type": S}}, "required": ["path"]},
         open_path, "files", reads=("path",), sensitive=_open_sensitive, status="Opening..."),
]
