"""Filing packages (zip): the iXBRL report is found, unsafe packages are refused."""

import zipfile

import pytest

from ukunits.documents import package, security

IX = b'<html xmlns:ix="http://www.xbrl.org/2013/inlineXBRL"><body>report</body></html>'


def _zip(tmp_path, members):
    p = tmp_path / "f.zip"
    with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return p


def test_finds_report_member(tmp_path):
    p = _zip(tmp_path, {"META-INF/x.xml": b"<x/>", "reports/annual.xhtml": IX, "reports/small.html": b"<html/>"})
    assert security.sniff(p) == "zip"
    assert package.scan(p)["report_member"] == "reports/annual.xhtml"
    assert package.read_report(p) == IX


def test_refuses_parent_paths(tmp_path):
    p = _zip(tmp_path, {"../evil.xhtml": IX})
    with pytest.raises(ValueError, match="unsafe member path"):
        package.scan(p)


def test_no_report(tmp_path):
    p = _zip(tmp_path, {"a.txt": b"x"})
    with pytest.raises(ValueError, match="no inline XBRL"):
        package.read_report(p)


def test_unpaged_report_is_cut_into_sections():
    from ukunits.documents.ixbrl import sections

    text = "\n\n".join(f"Paragraph {i} " + "word " * 150 for i in range(40))
    parts = sections(text, 4000)
    assert len(parts) > 5 and all(len(p) <= 4000 for p in parts)
    assert "\n\n".join(parts).replace("\n", "") == text.replace("\n", "")
