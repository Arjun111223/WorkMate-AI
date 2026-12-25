"""Create the sample vendor quotations used by the demo workflow and the tests.

    python tools/make_samples.py [target_folder]

Writes three realistic quotation PDFs, one damaged PDF and one unrelated
document, so the "compare vendor quotations" workflow can be tried without
touching your real Downloads folder.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pymupdf as fitz

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TARGET = ROOT / "samples" / "vendor_quotations"

QUOTES = [
    ("Quotation_Apex_Office_Supplies.pdf", "Apex Office Supplies Ltd.", "Q-2026-118", [
        ("Ergonomic office chair, mesh back, adjustable lumbar", 25, 189.00),
        ("Height-adjustable desk 140x70 cm, electric", 10, 420.00),
    ], "Delivery: 14 days from purchase order", "Warranty: 3 years on all furniture",
        "Payment terms: Net 30"),
    ("BrightDesk_quote_march.pdf", "BrightDesk Furniture Co.", "BD-5531", [
        ("Ergonomic office chair, fabric, fixed lumbar", 25, 165.00),
        ("Height-adjustable desk 140x70 cm, manual crank", 10, 365.00),
    ], "Delivery time: 21 days", "Warranty: 2 years",
        "Payment terms: 50% advance, balance on delivery"),
    ("NordWork_Quotation.pdf", "NordWork Solutions AB", "NW/Q/0904", [
        ("Ergonomic office chair, mesh, 4D armrests, adjustable lumbar", 25, 205.00),
        ("Height-adjustable desk 160x80 cm, dual motor", 10, 455.00),
    ], "Lead time: 7 working days", "Warranty: 5 years",
        "Payment terms: Net 45"),
]


def _quote_pdf(path: Path, vendor, ref, items, delivery, warranty, payment) -> None:
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    y = 60

    def line(text, size=11, bold=False, x=56):
        nonlocal y
        page.insert_text((x, y), text, fontsize=size, fontname="hebo" if bold else "helv")
        y += size + 9

    line(vendor, 18, True)
    line("QUOTATION", 14, True)
    line(f"Quotation no.: {ref}     Date: 2026-03-02     Valid for 30 days")
    line("Customer: Your Company - Procurement Department")
    y += 8
    line("Item                                                               Qty     Unit price (USD)    Amount", 10, True)
    total = 0.0
    for desc, qty, unit in items:
        amount = qty * unit
        total += amount
        line(f"{desc[:62]:<62}  {qty:>4}     {unit:>10,.2f}        {amount:>10,.2f}", 10)
    y += 6
    line(f"Total (USD, excl. tax): {total:,.2f}", 12, True)
    y += 6
    for t in (delivery, warranty, payment, "Specifications: see item descriptions above."):
        line(t)
    y += 10
    line("Thank you for your enquiry.", 10)
    doc.save(path)
    doc.close()


def make_samples(target: Path = DEFAULT_TARGET) -> list[Path]:
    target.mkdir(parents=True, exist_ok=True)
    made = []
    for name, *rest in QUOTES:
        p = target / name
        _quote_pdf(p, *rest)
        made.append(p)
    broken = target / "Quotation_Zenith_scan_DAMAGED.pdf"
    broken.write_bytes(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj << /Type /Catalog  [truncated download]")
    made.append(broken)
    other = fitz.open()
    pg = other.new_page()
    pg.insert_text((56, 80), "Team lunch menu - Friday", fontsize=16, fontname="hebo")
    pg.insert_text((56, 110), "Soup of the day, pasta, salad bar, fruit.", fontsize=11)
    other_path = target / "lunch_menu.pdf"
    other.save(other_path)
    other.close()
    made.append(other_path)
    return made


if __name__ == "__main__":
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_TARGET
    for p in make_samples(out):
        print(p)
