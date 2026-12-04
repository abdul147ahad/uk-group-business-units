from ukunits.locate import signals
from ukunits.locate.layout_plan import plan
from ukunits.locate.locator import locate, score_page
from ukunits.locate.roles import BUSINESS_DESCRIPTION, SEGMENT_NOTE

FILLER = "The Group continued to invest in its people and operations during the year.\n" * 6
CONTENTS = "Contents\n" + "\n".join(
    f"{name} {n}"
    for name, n in [
        ("Strategic report", 2),
        ("At a glance", 4),
        ("Business model", 6),
        ("Chair's statement", 8),
        ("Risk management", 20),
        ("Governance", 40),
        ("Directors' report", 60),
        ("Financial statements", 80),
        ("Notes", 90),
        ("Segment information", 95),
        ("Glossary", 150),
        ("Shareholder information", 152),
    ]
)


def word(text, conf, left, top, block=1, par=1, line=1, width=60, height=20):
    return [text, conf, left, top, width, height, block, par, line]


def two_columns():
    """Two blocks of prose side by side, five words per line, a wide gutter between them."""
    ws = []
    for line in range(1, 6):
        ws += [word(f"l{i}", 95, 100 + i * 70, line * 30, block=1, line=line) for i in range(5)]
        ws += [word(f"r{i}", 95, 900 + i * 70, line * 30, block=2, line=line) for i in range(5)]
    return ws


def test_contents_page_detected_and_prose_not():
    assert signals.is_contents_page(CONTENTS)
    assert not signals.is_contents_page(FILLER)


def test_a_table_of_figures_is_not_a_contents_page():
    rows = ["United Kingdom 3,103 2,642", "Germany 1,225 1,048", "Turkiye 442 307", "Spain 410 282",
            "Switzerland 362 440", "Italy 357 318", "France 327 332", "Ireland 202 324", "Netherlands 199 130",
            "Israel 139 73", "Norway 132 96", "Poland 107 141", "Sweden 95 28", "Portugal 82 121"]  # fmt: skip
    assert not signals.is_contents_page("2 Segmental analysis continued\n" + "\n".join(rows))
    notes = [("Segment information", 136), ("Revenue", 138), ("Operating costs", 140), ("Taxation", 142),
             ("Earnings per share", 144), ("Goodwill", 146), ("Leases", 148), ("Inventories", 150),
             ("Borrowings", 152), ("Provisions", 154), ("Share capital", 156), ("Related parties", 158)]  # fmt: skip
    numbered = "\n".join(f"{i} {name} {page}" for i, (name, page) in enumerate(notes, start=2))
    assert signals.is_contents_page(numbered)  # '2 Segment information 136': a note number, then a page
    two_columns = "\n".join(f"{a} {i} {b} {i + 90}" for i, (a, b) in enumerate(
        [("Mace at a glance", "Governance report"), ("The Mace difference", "Executive Board"),
         ("Strategic report", "Directors' report"), ("Market context", "Financial statements"),
         ("Our strategy", "Auditor's report"), ("Our business model", "Notes"), ("Performance", "Glossary"),
         ("Consult", "Contacts"), ("Construct", "Advisers"), ("Stakeholders", "Index"), ("Risk", "Addresses"),
         ("ESG", "Other information")], start=2))  # fmt: skip
    assert signals.is_contents_page("Our purpose\n" * 7 + two_columns)  # 'Contents' too far down to count


def test_segment_heading_counts_even_halfway_down_the_page():
    text = FILLER + "Note 2 Segmental reporting\nThe Group's operating segments are determined by the CODM.\n"
    score, reasons = score_page(text, SEGMENT_NOTE)
    assert score >= 10 and any("numbered segment heading" in r for r in reasons)


def test_ocr_misread_number_and_private_turnover_note():
    text = "§, Turnover\nThe group companies are engaged in a single class of business: excavators.\n"
    assert score_page(text, SEGMENT_NOTE)[0] >= SEGMENT_NOTE.min_score


def test_auditors_report_is_penalised():
    text = "Independent auditor's report to the members\nAt a glance\nWe provide insurance.\n"
    assert score_page(text, BUSINESS_DESCRIPTION)[0] < BUSINESS_DESCRIPTION.min_score


def test_locate_selects_the_note_and_its_continuation_but_never_the_contents():
    pages = {n: FILLER for n in range(1, 31)}
    pages[2] = CONTENTS
    pages[3] = "At a glance\nWe provide health insurance, health provision and aged care.\n" + FILLER
    pages[20] = "7. Segment information\nThe Group has three reportable segments.\n" + FILLER
    pages[21] = "7. Segment information continued\nReportable segments results are set out below.\n"
    located = locate("a" * 64, pages)
    assert {3, 20, 21} <= set(located.selected_pages())
    assert 2 not in located.all_pages()
    first = next(p for p in located.pages if p.role == "segment_note" and p.rank == 1)
    assert first.page == 20 and first.reasons


def test_low_confidence_share_and_columns():
    words = [word("a", 95, 0, 0), word("b", 40, 70, 0), word("c", 30, 140, 0), word("d", 90, 210, 0)]
    assert signals.low_confidence_share(words) == 0.5
    assert signals.text_columns(two_columns()) == 2
    assert signals.text_columns([word(f"w{i}", 95, i * 70, 0) for i in range(5)]) == 1


def record(text="x", method="ocr", words=None):
    return {"text": text, "method": method, "words": words or [word("ok", 95, 0, 0)]}


def test_plan_puts_key_pages_first_skips_exact_text_and_respects_the_cap():
    pages = {n: FILLER for n in range(1, 31)}
    pages[20] = "7. Segment information\nThe Group has three reportable segments.\n"
    pages[24] = "Segmental analysis\nReportable segments and the chief operating decision maker.\n"
    located = locate("a" * 64, pages)
    records = {n: record() for n in pages}
    records[24] = record(words=[word("x", 30, 0, 0), word("y", 95, 70, 0)])  # half the words unsure
    jobs = plan(located, records, max_pages=10, low_conf_share=0.07, gap_pages=(5,))
    assert jobs[0].page == 20 and jobs[0].triggers == ["key_page"]
    assert [j.page for j in jobs if j.triggers == ["extraction_gap"]] == [5]
    by_page = {j.page: j.triggers for j in jobs}
    assert by_page.get(24) in (["key_page"], ["ocr_struggled: low confidence"])

    records[20] = record(method="text_layer")  # exact text already: never re-read
    assert 20 not in {j.page for j in plan(located, records, max_pages=10, low_conf_share=0.07)}
    assert len(plan(located, records, max_pages=1, low_conf_share=0.07, gap_pages=(5, 6))) == 1
