from ukunits.documents.ocr import parse_tsv, words_to_text

HEADER = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext"


def row(level, block, par, line, word, text, conf=95):
    return f"{level}\t1\t{block}\t{par}\t{line}\t{word}\t10\t20\t30\t40\t{conf}\t{text}"


TSV = "\n".join(
    [
        HEADER,
        row(1, 0, 0, 0, 0, "", -1),  # page-level row: not a word
        row(5, 1, 1, 1, 1, "Our"),
        row(5, 1, 1, 1, 2, "divisions"),
        row(5, 1, 1, 2, 1, "Civil"),
        row(5, 1, 1, 2, 2, "Aerospace", 41.5),
        row(5, 1, 2, 1, 1, "Defence"),
        row(5, 1, 2, 1, 2, " ", 0),  # empty word: dropped
    ]
)


def test_parse_tsv_keeps_only_words_with_positions_and_confidence():
    words = parse_tsv(TSV)
    assert [w.text for w in words] == ["Our", "divisions", "Civil", "Aerospace", "Defence"]
    assert words[3].conf == 41.5 and (words[3].left, words[3].height) == (10, 40)


def test_words_to_text_rebuilds_lines_and_paragraphs():
    assert words_to_text(parse_tsv(TSV)) == "Our divisions\nCivil Aerospace\n\nDefence"
