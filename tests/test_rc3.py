"""Synthetic checks and split invariants for the separate development candidate."""
import pytest

from core.supplier import Proposal, Supplier, read_split
from core.supplier_rc3 import SupplierRC3, features, rerank, review_grade
from scripts.measure_rc3 import check_groups, folds

QUERY = "труба бесшовная 168х7 09г2с гост 8732-78"
ANSWER = "Труба бесшовная 168х7 09Г2С ГОСТ 8732-78"


def group(query, answer):
    return dict(query=query, first=answer, targets=[answer])


def choose(q, first, second):
    options = [first, second]
    evidence = {first.text: features(q, first.text, set()),
                second.text: features(q, second.text, {(168, 7)})}
    result = rerank(q, options, evidence)
    assert sorted(map(id, result)) == sorted(map(id, options))
    return result[0]


def test_size_tiebreak_and_stability():
    a = Proposal(ANSWER + " А", .8, ["проверка"])
    b = Proposal(ANSWER, .8, ["проверка"])
    assert choose(QUERY, a, b) is b
    shared = features(QUERY, a.text, {(168, 7)})
    assert rerank(QUERY, [a, b], {a.text: shared, b.text: shared})[0] is a
    clean = Proposal(a.text, .9, [])
    assert choose(QUERY, clean, b) is clean


@pytest.mark.parametrize("text", [ANSWER.replace("09Г2С", "13ХФА"),
                                  ANSWER.replace("8732-78", "32528-2013"),
                                  ANSWER + " описание" * 25])
def test_size_cannot_override_constraints(text):
    first = Proposal(ANSWER, .7, ["проверка"])
    assert choose(QUERY, first, Proposal(text, .8, ["проверка"])) is first


@pytest.mark.parametrize("term", ["муфта", "ОТТМ", "внутреннее покрытие"])
def test_explicit_requirements(term):
    a = Proposal(ANSWER + " " + term, .7, ["проверка"])
    assert choose(QUERY + " " + term.lower(), a, Proposal(ANSWER, .8, [])) is a


def test_standard_alone_cannot_override_weaker_match():
    a = Proposal(ANSWER.replace("8732-78", "32528-2013"), .8, ["стандарт"])
    assert choose(QUERY, a, Proposal(ANSWER, .5, ["проверка"])) is a


def test_review_does_not_mutate_rc2():
    q = QUERY.replace("09г2с", "09г2с-12")
    p = Proposal(ANSWER, .9, [])
    new = review_grade(q, p)
    assert new.reasons and new.text == p.text and not p.reasons
    full = Proposal(ANSWER.replace("09Г2С", "09Г2С-12"), .9, [])
    assert review_grade(q, full) is full


def test_temporal_alternatives_use_training_only():
    rows = [group(QUERY.replace("168", "159"), ANSWER.replace("168", "159")),
            group(QUERY.replace("168", "219"), ANSWER.replace("168", "219").replace("8732-78", "32528-2013"))]
    assert not SupplierRC3(rows[:1]).conflicting_standards(QUERY)
    model = SupplierRC3(rows)
    assert model.conflicting_standards(QUERY)
    assert not model.conflicting_standards(QUERY + " с покрытием")
    assert set(model.rows) == {row["query"] for row in rows}
    assert {p.text for p in model.recommend(QUERY)} == {p.text for p in Supplier(rows).recommend(QUERY)}
    assert not model.recommend("Болт М10")[0].text
    assert model.recommend("Болт М10")[0].reasons


def test_group_leakage():
    g = group(QUERY, ANSWER)
    with pytest.raises(ValueError):
        check_groups([g], [g])
    with pytest.raises(ValueError):
        check_groups([g], [group(QUERY.upper(), ANSWER)])
    train, val = read_split("train"), read_split("validation")
    check_groups(train, val)
    assert (len(train), len(val)) == (347, 75)
    dev = train + val
    seen = []
    for fit, held in folds(dev):
        check_groups(fit, held)
        seen.extend(g["query"] for g in held)
    assert sorted(seen) == sorted(g["query"] for g in dev)
