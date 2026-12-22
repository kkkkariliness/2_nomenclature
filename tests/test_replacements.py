from collections import Counter
from itertools import combinations

from scripts.replacements import (
    alternatives, evaluate_validation, group_pairs, partition, query_key, read_pairs, transfer,
)


def test_normalization_and_variants():
    assert query_key("Труба 89 × 6,5 или эквивалент") == query_key("Труба 89х6.5")
    first = "Труба бесшовная 89х6-К52 ТУ 123"
    second = "Труба НКТ 89х6-Д ГОСТ 633-80"
    for separator in (" или ", "", " "):
        assert alternatives(first + separator + second) == [first, second]
    assert alternatives(first + " Труба должна отвечать требованиям") == [
        first + " Труба должна отвечать требованиям"
    ]
    assert alternatives("'" + second) == [second]


def test_latest_year_and_multiple_references():
    rows = [dict(query="q", sheet="НГП", year=year, variants=[answer])
            for year, answer in [(2022, "a"), (2022, "a"), (2023, "b"), (2023, "c")]]
    group, = group_pairs(rows)
    assert group["first"] == "b"
    assert group["targets"] == ["b", "c"]
    assert group["references"] == ["a", "b", "c"]


def test_transfer():
    query = "Труба бесшовная группа 2 89х6,5 К52"
    assert transfer(query, "Труба И4-159х8-К60 ТУ 123") == "Труба И2-89х6.5-К52 ТУ 123"
    assert transfer(query, "Труба 159х8-К60-4 ТУ 123") == "Труба 89х6.5-К52-2 ТУ 123"
    assert transfer("Труба", "Труба 159х8-К60-4 ТУ 123") == "Труба 159х8-К60-4 ТУ 123"


def test_validation_uses_train_and_exact_answer():
    train = [{"query": "труба 89х6", "first": "Труба 89х6"}]
    validation = [{"query": "труба 89х7", "references": ["другой", "Труба 89х7"]}]
    result, = evaluate_validation(train, validation)
    assert result["nearest"] == train[0]["query"]
    assert not result["plain_em"] and result["moved_em"]


def test_source_counts_and_group_isolation():
    pairs = list(read_pairs())
    assert Counter(p["year"] for p in pairs) == {2022: 826, 2023: 968}
    assert len({(p["file"], p["sheet"], p["row"]) for p in pairs}) == 1794
    assert len({p["name"].strip() for p in pairs}) == 521
    assert len({" ".join(p["raw"].split()) for p in pairs}) == 578
    groups = group_pairs(pairs)
    assert len(groups) == 497
    splits = partition(groups)
    assert splits == partition(groups)
    keys = [{g["query"] for g in rows} for rows in splits.values()]
    assert all(a.isdisjoint(b) for a, b in combinations(keys, 2))
    assert set.union(*keys) == {p["query"] for p in pairs}
    assert [len(k) for k in keys] == [347, 75, 75]
    for rows in splits.values():
        assert abs(sum(g["sheet"] == "НГП" for g in rows) / len(rows) - 0.8) < 0.01
