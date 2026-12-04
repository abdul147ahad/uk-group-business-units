import pytest

from tests.conftest import PAGE_136
from ukunits.evidence.lines import PageLines, parse_ref


def test_lines_are_numbered_skipping_blanks_and_keep_exact_offsets():
    pl = PageLines(PAGE_136)
    assert pl.lines[0].text == "NOTES TO THE CONSOLIDATED FINANCIAL STATEMENTS"
    assert pl.lines[1].text == "2 Segmental analysis"  # blank line before it is not numbered
    for ln in pl.lines:
        assert PAGE_136[ln.start : ln.end] == ln.text


def test_span_and_lines_covering_round_trip():
    pl = PageLines(PAGE_136)
    start, end = pl.span(3, 4)
    assert PAGE_136[start:end].endswith("three divisions are set out below.")
    assert pl.lines_covering(start, end) == (3, 4)
    with pytest.raises(IndexError):
        pl.span(9, 12)


def test_render_and_parse_ref():
    assert PageLines("a\n\nb").render(7) == "p7.L1: a\np7.L2: b"
    assert parse_ref("p136.L12") == (136, 12, 12)
    assert parse_ref("p136.L12-L14") == (136, 12, 14)
    assert parse_ref(" p136.L12-14 ") == (136, 12, 14)
    with pytest.raises(ValueError):
        parse_ref("page 136 line 12")
