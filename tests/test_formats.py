from ukunits.documents.formats import classify_xhtml


def test_ixbrl_detected_by_namespace(tmp_path):
    doc = tmp_path / "a.xhtml"
    doc.write_bytes(b'<?xml version="1.0"?><html xmlns:ix="http://www.xbrl.org/2013/inlineXBRL"></html>')
    assert classify_xhtml(doc) == {"format": "ixbrl"}
    doc.write_bytes(b"<html></html>")
    assert classify_xhtml(doc) == {"format": "xhtml_not_ixbrl"}
