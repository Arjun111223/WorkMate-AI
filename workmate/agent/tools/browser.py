"""Browser automation with Playwright (visible Chromium, separate WorkMate profile).

The user signs in to their own accounts in this browser themselves; WorkMate
never types passwords.  Submitting forms and clicking send/pay/order-style
buttons always asks the user first.
"""
from __future__ import annotations

import re
from pathlib import Path

from workmate.paths import DATA_DIR

from ..folders import resolve_path
from .base import PermissionDenied, Tool, ToolError, ToolResult
from .desktop import RISKY_WORDS

S = "string"
PROFILE = DATA_DIR / "browser_profile"

SNAPSHOT_JS = r"""
() => {
  const sel = 'a,button,input,select,textarea,[role=button],[role=link],[role=tab],[role=menuitem],[contenteditable=true]';
  const out = []; let i = 0;
  document.querySelectorAll('[data-wm]').forEach(e => e.removeAttribute('data-wm'));
  for (const el of document.querySelectorAll(sel)) {
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) continue;
    const st = getComputedStyle(el);
    if (st.visibility === 'hidden' || st.display === 'none') continue;
    i++; el.setAttribute('data-wm', String(i));
    const label = (el.getAttribute('aria-label') || el.innerText || el.value || el.getAttribute('placeholder') ||
                   el.getAttribute('title') || el.getAttribute('name') || '').trim().replace(/\s+/g, ' ').slice(0, 80);
    out.push({id: i, tag: el.tagName.toLowerCase(), type: (el.getAttribute('type') || '').toLowerCase(),
              label, href: (el.getAttribute('href') || '').slice(0, 120),
              inForm: !!el.closest('form'), name: el.getAttribute('name') || ''});
    if (i >= 160) break;
  }
  return {title: document.title, url: location.href, text: (document.body ? document.body.innerText : '').slice(0, 7000),
          elements: out};
}
"""


class BrowserSession:
    def __init__(self):
        self._pw = None
        self.context = None
        self.page = None
        self.elements: dict[int, dict] = {}

    def ensure(self):
        if self.context is not None:
            try:
                if self.page is None or self.page.is_closed():
                    self.page = self.context.pages[-1] if self.context.pages else self.context.new_page()
                return self.page
            except Exception:
                self.close()
        from playwright.sync_api import sync_playwright
        PROFILE.mkdir(parents=True, exist_ok=True)
        self._pw = sync_playwright().start()
        self.context = self._pw.chromium.launch_persistent_context(
            str(PROFILE), headless=False, accept_downloads=True, viewport={"width": 1280, "height": 800})
        self.page = self.context.pages[0] if self.context.pages else self.context.new_page()
        return self.page

    def close(self):
        try:
            if self.context is not None:
                self.context.close()
        except Exception:
            pass
        try:
            if self._pw is not None:
                self._pw.stop()
        except Exception:
            pass
        self._pw = self.context = self.page = None
        self.elements = {}


def _session(ctx) -> BrowserSession:
    s = ctx.shared.get("browser")
    if s is None:
        s = ctx.shared["browser"] = BrowserSession()
    return s


def _snapshot(ctx, s: BrowserSession) -> tuple[dict, str]:
    page = s.ensure()
    try:
        page.wait_for_load_state("domcontentloaded", timeout=10000)
    except Exception:
        pass
    data = page.evaluate(SNAPSHOT_JS)
    s.elements = {e["id"]: e for e in data["elements"]}
    lines = [f"[{e['id']}] {e['tag']}{'/' + e['type'] if e['type'] else ''}: {e['label'] or e['name'] or e['href']}"
             for e in data["elements"]]
    text = (f"Page: {data['title']}\nURL: {data['url']}\n\nInteractive elements (use the [id]):\n" + "\n".join(lines)
            + f"\n\nPage text:\n{data['text']}")
    return data, text


def browser_open(ctx, a):
    url = a["url"].strip()
    if not re.match(r"^https?://", url):
        url = "https://" + url
    s = _session(ctx)
    page = s.ensure()
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=30000)
    except Exception as exc:
        raise ToolError(f"could not open {url}: {exc}")
    data, text = _snapshot(ctx, s)
    return ToolResult(value=data["url"], summary=text)


def browser_read_page(ctx, a):
    s = _session(ctx)
    if s.context is None:
        raise ToolError("the browser is not open (use browser_open first)")
    data, text = _snapshot(ctx, s)
    return ToolResult(value=data["url"], summary=text)


def _element(ctx, a) -> tuple[BrowserSession, dict]:
    s = _session(ctx)
    if s.context is None:
        raise ToolError("the browser is not open")
    el = s.elements.get(int(a["element_id"]))
    if el is None:
        raise ToolError("unknown element id; call browser_read_page to refresh the element list")
    return s, el


def _risky_click(ctx, a):
    s = ctx.shared.get("browser")
    el = s.elements.get(int(a["element_id"])) if s else None
    if not el:
        return None
    if el["type"] == "submit" or (el["tag"] == "button" and el["inForm"] and el["type"] in ("", "submit")) \
            or RISKY_WORDS.search(el["label"] or ""):
        return f"Click “{el['label'] or el['tag']}” on {s.page.url if s.page else 'the page'}? " \
               "This may submit a form, send, buy or delete something."
    return None


def browser_click(ctx, a):
    s, el = _element(ctx, a)
    page = s.page
    try:
        page.locator(f'[data-wm="{el["id"]}"]').first.click(timeout=10000)
        page.wait_for_load_state("domcontentloaded", timeout=10000)
    except Exception as exc:
        raise ToolError(f"could not click “{el['label']}”: {exc}")
    ctx.control.sleep(0.8)
    data, text = _snapshot(ctx, s)
    return ToolResult(value=data["url"], summary=f"Clicked “{el['label']}”.\n\n{text}")


def _is_search(el) -> bool:
    blob = f"{el['type']} {el['name']} {el['label']}".lower()
    return el["type"] == "search" or "search" in blob or el["name"] in ("q", "query", "s")


def _risky_type(ctx, a):
    s = ctx.shared.get("browser")
    el = s.elements.get(int(a["element_id"])) if s else None
    if el and a.get("press_enter") and not _is_search(el):
        return f"Type into “{el['label'] or el['name']}” and press Enter on {s.page.url}? This submits the form."
    return None


def browser_type(ctx, a):
    s, el = _element(ctx, a)
    if el["type"] == "password" or re.search(r"pass(word|code)|\bpin\b|cvv|card number", f"{el['label']} {el['name']}", re.I):
        raise PermissionDenied("WorkMate never types passwords or card details. Please sign in yourself in the "
                               "WorkMate browser window, then ask me to continue.")
    loc = s.page.locator(f'[data-wm="{el["id"]}"]').first
    try:
        loc.fill(a["text"], timeout=10000)
        if a.get("press_enter"):
            loc.press("Enter")
            s.page.wait_for_load_state("domcontentloaded", timeout=15000)
    except Exception as exc:
        raise ToolError(f"could not type into “{el['label']}”: {exc}")
    ctx.control.sleep(0.6)
    data, text = _snapshot(ctx, s)
    return ToolResult(value=data["url"], summary=f"Typed into “{el['label'] or el['name']}”.\n\n{text}")


def browser_download(ctx, a):
    s, el = _element(ctx, a)
    folder = resolve_path(a.get("folder") or "Downloads")
    folder.mkdir(parents=True, exist_ok=True)
    try:
        with s.page.expect_download(timeout=60000) as info:
            s.page.locator(f'[data-wm="{el["id"]}"]').first.click()
        dl = info.value
        target = folder / dl.suggested_filename
        i = 2
        while target.exists():
            target = folder / f"{Path(dl.suggested_filename).stem} ({i}){Path(dl.suggested_filename).suffix}"
            i += 1
        dl.save_as(str(target))
    except Exception as exc:
        raise ToolError(f"download failed: {exc}")
    return ToolResult(value=str(target), summary=f"Downloaded {target.name} to {folder}", outputs=[str(target)])


def _verify_download(ctx, a, r):
    p = Path(r.value)
    return (p.exists() and p.stat().st_size > 0, "file saved" if p.exists() else "file missing")


def browser_back(ctx, a):
    s = _session(ctx)
    if s.page is None:
        raise ToolError("the browser is not open")
    s.page.go_back()
    data, text = _snapshot(ctx, s)
    return ToolResult(value=data["url"], summary=text)


def browser_close(ctx, a):
    s = ctx.shared.pop("browser", None)
    if s:
        s.close()
    return ToolResult(value=True, summary="Closed the browser")


E = {"type": "integer", "description": "element [id] from the latest page snapshot"}
TOOLS = [
    Tool("browser_open", "Open a web page in WorkMate's browser. Returns page text and numbered interactive elements.",
         {"type": "object", "properties": {"url": {"type": S}}, "required": ["url"]},
         browser_open, "browser", needs_control=True, status="Opening the web page..."),
    Tool("browser_read_page", "Re-read the current page (text + numbered elements).",
         {"type": "object", "properties": {}}, browser_read_page, "browser", needs_control=True,
         status="Reading the page..."),
    Tool("browser_click", "Click an element by its [id] from the latest snapshot.",
         {"type": "object", "properties": {"element_id": E}, "required": ["element_id"]},
         browser_click, "browser", needs_control=True, sensitive=_risky_click, status="Clicking on the page..."),
    Tool("browser_type", "Type into an input by [id]; press_enter to submit (search boxes don't need approval).",
         {"type": "object", "properties": {"element_id": E, "text": {"type": S}, "press_enter": {"type": "boolean"}},
          "required": ["element_id", "text"]},
         browser_type, "browser", needs_control=True, sensitive=_risky_type, status="Filling in the page..."),
    Tool("browser_download", "Click a download link/button by [id] and save the file into a folder (default Downloads).",
         {"type": "object", "properties": {"element_id": E, "folder": {"type": S, "description": "e.g. 'Downloads'"}},
          "required": ["element_id", "folder"]},
         browser_download, "browser", writes=("folder",), needs_control=True, verify=_verify_download,
         status="Downloading the file..."),
    Tool("browser_back", "Go back to the previous page.", {"type": "object", "properties": {}},
         browser_back, "browser", needs_control=True, status="Going back..."),
    Tool("browser_close", "Close WorkMate's browser.", {"type": "object", "properties": {}},
         browser_close, "browser", needs_control=True, status="Closing the browser..."),
]
