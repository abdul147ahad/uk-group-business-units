from ukunits.evidence.quotes import find_quote, normalise

PAGE = (
    "2 Segmental analysis\n\nThe Group's three divisions are set out below.\n"
    "Civil Aerospace development, manufacture, marketing and sales of commercial aero engines\n"
    "ECLs are calculated for alt financial assets in scope, regardless of"
)


def test_exact_match_scores_one_and_points_at_original_text():
    m = find_quote("The Group\u2019s three   divisions are set out below.", PAGE)
    assert m.score == 1.0
    assert PAGE[m.start : m.end] == "The Group's three divisions are set out below."


def test_small_ocr_slip_still_found():
    m = find_quote("ECLs are calculated for all financial assets in scope", PAGE)
    assert 0.95 <= m.score < 1.0 and m.found()
    assert "alt financial" in PAGE[m.start : m.end]


def test_invented_quote_is_not_found():
    assert not find_quote("Power Systems sells onsite power and propulsion to data centres", PAGE).found()


def test_normalise_keeps_index_to_original():
    text, index = normalise("A  \u2018B\u2019")
    assert text == "a 'b'" and index == [0, 1, 3, 4, 5]


def test_picks_the_closest_word_not_the_first_similar_one():
    # Regression: Shell glossary page held "gigojoule" (OCR of "gigajoule") and "megajoule".
    page = "GJ gigojoule GW gigowatt\nmegajoule a unit of energy equal to one million joules"
    m = find_quote("gigajoule", page)
    assert page[m.start : m.end] == "gigojoule"
    assert m.score == 0.889  # one wrong letter in nine: real, but too short to pass the 0.95 bar
