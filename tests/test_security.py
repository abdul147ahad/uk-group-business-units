import pytest

from ukunits.documents.security import check, scan_pdf, sniff


def test_type_comes_from_magic_bytes_not_extension(tmp_path):
    fake = tmp_path / "report.pdf"
    fake.write_bytes(b"<html><body>not a pdf</body></html>")
    assert sniff(fake) == "xhtml"
    with pytest.raises(ValueError):
        check(fake, "pdf")


def test_pdf_action_names_need_a_delimiter(tmp_path):
    pdf = tmp_path / "a.pdf"
    # '/JSq' inside binary data is noise; '/JS (' and '/OpenAction ' are real PDF names.
    pdf.write_bytes(b"%PDF-1.4\n...\x00/JSq\x9f...<< /OpenAction 5 0 R /JS (app.alert(1)) >>")
    assert scan_pdf(pdf)["action_names"] == {"OpenAction": 1, "JS": 1}


def test_xhtml_scripts_counted(tmp_path):
    doc = tmp_path / "a.xhtml"
    doc.write_bytes(b'<?xml version="1.0"?><html><script>x</script><img src="https://t.example/p.gif"/></html>')
    assert check(doc, "xhtml") == {"script_tags": 1, "external_refs": 1}
