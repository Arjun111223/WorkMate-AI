"""Windows OCR must work both normally and while an asyncio loop is running on the
same thread (Playwright's sync API leaves one running on the agent thread)."""
import asyncio

import pytest
from PIL import Image, ImageDraw, ImageFont

from workmate.agent.tools.screen import ocr_image


def _image():
    img = Image.new("RGB", (520, 90), "white")
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("arial.ttf", 34)
    except OSError:
        pytest.skip("Arial not available")
    d.text((12, 22), "Vendor Quotation 12,500", fill="black", font=font)
    return img


def test_ocr_reads_text():
    text, words = ocr_image(_image())
    assert "Quotation" in text and words


def test_ocr_inside_running_event_loop():
    async def inside():
        return ocr_image(_image())[0]
    assert "Quotation" in asyncio.run(inside())
