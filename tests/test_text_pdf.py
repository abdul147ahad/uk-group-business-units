"""Text PDFs (the third format the brief names): detected by their text layer and read without OCR, with page
numbers kept. None of the 178 filings downloaded so far had a text layer, so these tests build one."""

from pathlib import Path

from ukunits.documents.formats import classify_pdf
from ukunits.pipeline.read import read_chunk

PAGES = [
    ["Strategic report", "The Group has two reportable segments: Retail and Wholesale."],
    ["4. Segment information", "Retail sells groceries through 300 stores; Wholesale supplies independent shops."],
]


def text_pdf(path: Path, pages: list[list[str]]) -> Path:
    """A minimal, valid PDF whose pages carry real text (Helvetica), one line per string."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", None, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for lines in pages:
        ops = "BT /F1 11 Tf 72 760 Td " + " 0 -16 Td ".join(f"({ln}) Tj" for ln in lines) + " ET"
        objs.append(f"<< /Length {len(ops)} >>\nstream\n{ops}\nendstream")
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R >> >> "
                    f"/Contents {len(objs)} 0 R >>")  # fmt: skip
        kids.append(f"{len(objs)} 0 R")
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    out, offsets = b"%PDF-1.4\n", []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{body}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    path.write_bytes(out)
    return path


def test_text_pdf_is_classified_by_its_text_layer(tmp_path):
    info = classify_pdf(text_pdf(tmp_path / "accounts.pdf", PAGES))
    assert info["format"] == "text_pdf"
    assert info["pages"] == 2 and info["text_pages"] == 2


def test_text_pdf_pages_are_read_from_the_text_layer_with_page_numbers(tmp_path):
    path = text_pdf(tmp_path / "accounts.pdf", PAGES)
    pages = read_chunk(str(path), [1, 2], dpi=150)
    assert [p["page"] for p in pages] == [1, 2]
    assert all(p["method"] == "text_layer" for p in pages)  # no OCR
    assert "two reportable segments: Retail and Wholesale" in pages[0]["text"]
    assert "Wholesale supplies independent shops" in pages[1]["text"]
