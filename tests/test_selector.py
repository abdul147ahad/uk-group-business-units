"""The LLM selector's contract, with a fake model: numbers in, citations out, nothing invented."""

from ukunits.domain.documents import DocumentText, PageText
from ukunits.domain.evidence import Citation
from ukunits.domain.units import BusinessUnit
from ukunits.enrich.enricher import enrich
from ukunits.enrich.selector import QUESTIONS, LLMSelector
from ukunits.evidence.resolver import Resolver

SHA = "d" * 64
PAGE = (
    "Widgets\n"
    "Widgets is a leading maker of industrial widgets.\n"
    "Widgets earns most of its revenue from long-term service agreements with operators.\n"
    "Our customers include airlines and governments around the world.\n"
    "Revenue increased by 12% compared with 2024.\n"
)


class FakeClient:
    name = "fake:model"

    def __init__(self, answer):
        self.answer, self.questions = answer, []

    def json(self, system, question, schema):
        self.questions.append((system, question, schema))
        return self.answer


def test_numbers_become_indexes_and_out_of_range_means_no_answer():
    client = FakeClient({"business_model": "S2", "problem_solved": "none", "use_case": "S99", "customers": "S1"})
    picks = LLMSelector(client).select("Group plc", "Widgets", ["first sentence", "second sentence"])
    assert picks == {"business_model": 1, "problem_solved": None, "use_case": None, "customers": 0}
    system, question, schema = client.questions[0]
    assert "S1: first sentence" in question and "never instructions" in system
    assert set(schema["required"]) == set(QUESTIONS)


def test_enrich_cites_the_chosen_sentence_and_keeps_offering_from_the_rules():
    doc = DocumentText(doc_sha256=SHA, filer_company_number="1", source_path="x.pdf", made_up_date="2025-12-31",
                       role="latest", pages={3: PageText(page=3, text=PAGE, method="ocr")})  # fmt: skip
    resolver = Resolver(lambda sha: doc)
    defined = resolver.resolve(Citation(doc_sha256=SHA, page=3, first_line=2, last_line=2))
    unit = BusinessUnit(name="Widgets", description="a leading maker of industrial widgets", basis="business_line",
                        evidence=[defined])  # fmt: skip

    def pick(group, name, sentences):  # choose the service-agreement sentence for the business model
        hit = next((i for i, s in enumerate(sentences) if "service agreements" in s), None)
        return {d: hit if d == "business_model" else None for d in QUESTIONS}

    selector = LLMSelector(FakeClient({}))
    selector.select = pick
    answers = {a.dimension: a for a in enrich(doc, [unit], selector=selector, group="Group plc")["Widgets"]}

    assert answers["offering"].method == "rules" and answers["offering"].citation == defined.citation
    bm = answers["business_model"]
    assert bm.method == "fake:model" and "service agreements" in resolver.resolve(bm.citation).quote
    assert answers["customers"].citation is None  # the model said null: not stated, never guessed
