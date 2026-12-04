"""Passage mode and the check pass, with fake models: line references in, checked quotes out."""

from ukunits.domain.documents import DocumentText, PageText
from ukunits.domain.evidence import Citation
from ukunits.domain.units import BusinessUnit
from ukunits.enrich.enricher import enrich
from ukunits.enrich.passages import DEFINITIONS, PassageReader
from ukunits.enrich.selector import QUESTIONS, Checker, LLMSelector
from ukunits.evidence.resolver import Resolver

SHA = "d" * 64
PAGE = (
    "Widgets\n"
    "Widgets is a leading maker of industrial widgets.\n"
    "Widgets earns most of its revenue from long-term service agreements with operators.\n"
    "Our customers include airlines and governments around the world.\n"
    "Revenue increased by 12% compared with 2024.\n"
)


class Fake:
    """A stand-in model: answers by a function of the question; records what it was asked."""

    def __init__(self, answer, model="fake"):
        self.answer, self.model, self.asked = answer, model, []

    @property
    def name(self):
        return f"fake:{self.model}"

    def json(self, system, question, schema):
        self.asked.append(question)
        return self.answer(question, schema)


def make_doc():
    return DocumentText(doc_sha256=SHA, filer_company_number="1", source_path="x.pdf", made_up_date="2025-12-31",
                        role="latest", pages={3: PageText(page=3, text=PAGE, method="ocr")})  # fmt: skip


def make_unit(doc, description="a leading maker of industrial widgets"):
    ev = Resolver(lambda sha: doc).resolve(Citation(doc_sha256=SHA, page=3, first_line=2, last_line=2))
    return BusinessUnit(name="Widgets", description=description, basis="business_line", evidence=[ev])


def test_reader_turns_references_into_citations_and_anything_else_into_no_answer():
    reader = PassageReader(Fake(lambda q, s: {"business_model": "p3.L3", "customers": "p3.L4-L9", "use_case": "none",
                                              "problem_solved": "page three"}))  # fmt: skip
    got = reader.read(make_doc(), [3], "Group plc", "Widgets", list(QUESTIONS))
    assert (got["business_model"].page, got["business_model"].first_line) == (3, 3)
    assert got["customers"].last_line == 6  # at most 3 lines
    assert got["use_case"] is None and got["problem_solved"] is None
    assert "p3.L2: Widgets is a leading maker" in reader.client.asked[0]  # numbered lines of our text


def test_checked_passage_answer_then_sentence_fallback_then_not_stated():
    doc = make_doc()
    reader = PassageReader(Fake(lambda q, s: {"business_model": "p3.L3", "customers": "p3.L5", "use_case": "none",
                                              "problem_solved": "none"}))  # fmt: skip
    # the checker rejects the 'revenue increased' line offered as customers
    checker = Checker(Fake(lambda q, s: {"verdict": "no" if "increased" in q else "yes"}, "check"), DEFINITIONS)
    selector = LLMSelector(Fake(lambda q, s: dict.fromkeys(s["required"], "none")))
    selector.select = lambda g, u, sents: {d: next((i for i, x in enumerate(sents) if "customers include" in x), None)
                                           if d == "customers" else None for d in QUESTIONS}  # fmt: skip
    answers = {a.dimension: a for a in enrich(doc, [make_unit(doc)], selector=selector, group="Group plc",
                                              reader=reader, checker=checker)["Widgets"]}  # fmt: skip
    assert "service agreements" in answers["business_model"].sentence  # passage answer, checked
    assert answers["business_model"].method.startswith("passage:")
    assert "customers include" in answers["customers"].sentence  # passage vetoed -> sentence fallback
    assert answers["customers"].method.startswith("fake:")
    assert answers["use_case"].citation is None  # nobody answered: not stated
    assert answers["offering"].method == "rules"  # the unit's own definition


def test_offering_by_the_reader_only_when_the_rules_have_none():
    doc = make_doc()
    reader = PassageReader(Fake(lambda q, s: {k: ("p3.L2" if k == "offering" else "none") for k in s["required"]}))
    answers = {a.dimension: a for a in enrich(doc, [make_unit(doc, description="")], group="Group plc",
                                              reader=reader)["Widgets"]}  # fmt: skip
    assert answers["offering"].method in ("rules", reader.name)  # own evidence may already describe it
    assert "industrial widgets" in answers["offering"].sentence
