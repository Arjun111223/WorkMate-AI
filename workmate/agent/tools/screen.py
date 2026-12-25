"""Screen observation: screenshots, Windows OCR, OpenCV change detection, vision."""
from __future__ import annotations

import asyncio
import io
import logging
from dataclasses import dataclass

import numpy as np

from ..prompts import UNTRUSTED_RULE
from .base import Tool, ToolError, ToolResult

log = logging.getLogger(__name__)
S = "string"


@dataclass
class OcrWord:
    text: str
    x: int
    y: int
    w: int
    h: int

    @property
    def center(self) -> tuple[int, int]:
        return self.x + self.w // 2, self.y + self.h // 2


def screenshot():
    """Full virtual-desktop screenshot as a PIL image (plus its origin)."""
    from PIL import ImageGrab
    img = ImageGrab.grab(all_screens=True)
    import ctypes
    ox = ctypes.windll.user32.GetSystemMetrics(76)     # SM_XVIRTUALSCREEN
    oy = ctypes.windll.user32.GetSystemMetrics(77)
    return img, (ox, oy)


def _png(img) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


async def _ocr_async(rgba: np.ndarray):
    from winrt.windows.graphics.imaging import BitmapAlphaMode, BitmapPixelFormat, SoftwareBitmap
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.storage.streams import DataWriter
    h, w = rgba.shape[:2]
    bgra = rgba[..., [2, 1, 0, 3]].copy()
    writer = DataWriter()
    writer.write_bytes(bgra.tobytes())
    bmp = SoftwareBitmap.create_copy_from_buffer(writer.detach_buffer(), BitmapPixelFormat.BGRA8, w, h,
                                                 BitmapAlphaMode.PREMULTIPLIED)
    engine = OcrEngine.try_create_from_user_profile_languages()
    if engine is None:
        raise ToolError("Windows OCR is not available for your display language")
    return await engine.recognize_async(bmp)


def _run_async(fn, *args):
    """Run a coroutine to completion even if this thread already has a running event loop
    (the browser tool leaves one on the agent thread): use a short-lived helper thread."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(fn(*args))
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(1) as pool:
        return pool.submit(lambda: asyncio.run(fn(*args))).result()


def ocr_image(img, scale: float = 1.0) -> tuple[str, list[OcrWord]]:
    """Run Windows' built-in OCR on a PIL image. Returns (text, words with screen boxes)."""
    import cv2
    rgb = np.asarray(img.convert("RGB"))
    if scale != 1.0:
        rgb = cv2.resize(rgb, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    rgba = np.dstack([rgb, np.full(rgb.shape[:2], 255, np.uint8)])
    try:
        result = _run_async(_ocr_async, rgba)
    except ImportError as exc:
        raise ToolError(f"Windows OCR components are missing ({exc})")
    words, lines = [], []
    for line in result.lines:
        lines.append(line.text)
        for wd in line.words:
            r = wd.bounding_rect
            words.append(OcrWord(wd.text, int(r.x / scale), int(r.y / scale), int(r.width / scale),
                                 int(r.height / scale)))
    return "\n".join(lines), words


def ocr_png(png: bytes) -> str:
    """OCR for scanned document pages."""
    from PIL import Image
    img = Image.open(io.BytesIO(png))
    text, _ = ocr_image(img, scale=1.0)
    return text


def find_text(words: list[OcrWord], target: str) -> list[tuple[int, int, int, int]]:
    """Boxes (x, y, w, h) where the (possibly multi-word) target text appears."""
    t = [x.lower() for x in target.split()]
    if not t:
        return []
    hits = []
    low = [w.text.lower() for w in words]
    for i in range(len(words) - len(t) + 1):
        seq = low[i:i + len(t)]
        if all(a.strip(".,:;!?()[]") == b.strip(".,:;!?()[]") or (len(b) > 3 and b in a) for a, b in zip(seq, t)):
            ws = words[i:i + len(t)]
            x0, y0 = min(w.x for w in ws), min(w.y for w in ws)
            x1, y1 = max(w.x + w.w for w in ws), max(w.y + w.h for w in ws)
            hits.append((x0, y0, x1 - x0, y1 - y0))
    return hits


def screen_change(before, after) -> float:
    """Fraction of pixels that changed noticeably (OpenCV), used to verify UI actions."""
    import cv2
    a = cv2.cvtColor(np.asarray(before.convert("RGB")), cv2.COLOR_RGB2GRAY)
    b = cv2.cvtColor(np.asarray(after.convert("RGB")), cv2.COLOR_RGB2GRAY)
    if a.shape != b.shape:
        return 1.0
    a = cv2.resize(a, (a.shape[1] // 4, a.shape[0] // 4))
    b = cv2.resize(b, (b.shape[1] // 4, b.shape[0] // 4))
    diff = cv2.absdiff(a, b)
    return float((diff > 25).mean())


# ----------------------------------------------------------------------------
def observe_screen(ctx, a):
    img, (ox, oy) = screenshot()
    text, words = ocr_image(img)
    question = a.get("question") or ""
    out = f"Screen text (OCR):\n{text[:4000]}"
    if question and ctx.llm.available:
        small = img.copy()
        small.thumbnail((1600, 1600))
        desc = ctx.llm.describe_image(_png(small), f"{UNTRUSTED_RULE}\nThis is the user's screen. {question}\n"
                                      "Answer briefly and factually.", cancel=ctx.control.is_cancelled)
        out = f"Answer: {desc}\n\n" + out
    ctx.shared["last_screen"] = img
    return ToolResult(value={"text": text, "answer": out}, summary=out)


def find_text_on_screen(ctx, a):
    img, (ox, oy) = screenshot()
    _, words = ocr_image(img)
    boxes = find_text(words, a["text"])
    if not boxes:
        raise ToolError(f"“{a['text']}” is not visible on screen")
    pts = [{"x": x + w // 2 + ox, "y": y + h // 2 + oy} for x, y, w, h in boxes]
    return ToolResult(value=pts, summary=f"Found “{a['text']}” at " + ", ".join(f"({p['x']}, {p['y']})" for p in pts))


TOOLS = [
    Tool("observe_screen", "Look at the screen: returns the visible text (OCR) and, if a question is given, an "
         "AI description answering it.",
         {"type": "object", "properties": {"question": {"type": S}}},
         observe_screen, "screen", needs_control=True, status="Looking at the screen..."),
    Tool("find_text_on_screen", "Find where a piece of text is visible on screen; returns screen coordinates.",
         {"type": "object", "properties": {"text": {"type": S}}, "required": ["text"]},
         find_text_on_screen, "screen", needs_control=True, status="Searching the screen..."),
]
