from collections import Counter

import pytest

from core.supplier import Supplier, adapt, read_split
from scripts.measure import evaluate, summary
from scripts.replacements import evaluate_validation, query_key


def test_history_warns_without_overwriting_requested_wall():
    query = "труба бесшовная 108х5 к52"
    original = "Труба бесшовная 108х7-К52 ТУ 123"
    engine = Supplier([dict(query=query, first=original, targets=[original])])
    first = engine.recommend(query)[0]
    assert "108х5" in first.text
    assert any("истории" in reason for reason in first.reasons)


def test_decimal_style_and_thread_are_checked_separately():
    query = "труба обсадная оттм 168х7.5-д"
    answer = "Труба обсадная ОТТГ-168х7.5-Д ГОСТ 632-80"
    engine = Supplier([dict(query=query, first=answer, targets=[answer])])
    assert engine.format_size(answer.replace(".", ",")) == answer
    assert any("ОТТМ" in r for r in engine.check(query, answer, 1).reasons)
    assert adapt(query, "Труба обсадная 3-Е ОТТМ-168х8-Л ГОСТ 632-80") == (
        "Труба обсадная 3-Е ОТТМ-168х7.5-Д ГОСТ 632-80")


def test_development_protocol():
    train, val = read_split("train"), read_split("validation")
    assert [len(train), len(val)] == [347, 75]
    assert Counter(row["sheet"] for row in val) == {"НГП": 60, "ОБС, НКТ": 15}
    keys = {query_key(row["query"]) for row in train + val}
    assert len(keys) == 422
    for row in train + val:
        assert row["first"] in row["targets"]
        assert set(row["targets"]) <= set(row["references"])
        assert row["references"] == sorted(set(row["references"]))
    with pytest.raises(ValueError):
        evaluate(train, train[:1])
    audit = evaluate(train, val)
    engine = Supplier(train)
    assert set(engine.rows) == {row["query"] for row in train}
    for actual, other in zip(audit, evaluate_validation(train, val), strict=True):
        assert actual["nearest"] == other["nearest"]
        assert actual["transfer"]["text"] == other["moved"]
        assert actual["tfidf"]["text"] == other["plain"]
        assert actual["supplier"]["text"] == engine.recommend(actual["query"])[0].text
        for key in ("supplier", "transfer", "tfidf"):
            assert actual[key]["em"] == (actual[key]["text"] in actual["references"])
    report = summary(audit)
    assert report["transfer"]["hits"] == 53
    assert report["supplier"]["false_flags"] + report["supplier"]["caught"] == report["supplier"]["flagged"]
