import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from ukunits.evaluation.answer_key import GroupKey

KEY = json.loads((Path(__file__).resolve().parents[1] / "eval" / "answer_key.json").read_text())


@pytest.mark.parametrize("group", KEY["groups"], ids=lambda g: g["group_name"])
def test_committed_answer_key_entries_are_valid(group):
    GroupKey.model_validate(group)


def jcb():
    return json.loads(json.dumps(next(g for g in KEY["groups"] if g["group_id"] == 15)))


@pytest.mark.parametrize(
    "break_it",
    [
        lambda g: g["units"][0]["dimensions"].pop("customers"),  # a dimension missing
        lambda g: g["units"][0]["dimensions"]["offering"].pop("quote"),  # an answer without its quote
        lambda g: g["prior_year"]["changes"][0].update(change="tweaked"),  # unknown change type
        lambda g: g["units"][0].update(quote="word " * 41),  # quote over 40 words
        lambda g: g["units"][0].update(page=0),  # pages are 1-based
        lambda g: g["units"][0].update(basis="region"),  # unknown basis
    ],
)
def test_typical_drafting_mistakes_are_rejected(break_it):
    g = jcb()
    break_it(g)
    with pytest.raises(ValidationError):
        GroupKey.model_validate(g)
