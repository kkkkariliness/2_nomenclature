from io import BytesIO

import pytest
from lxml import html
from openpyxl import load_workbook

from app.manager import create_manager
from core.supplier import Supplier, read_split
from scripts.measure import compare
from scripts.replacements import ROOT


@pytest.fixture(scope="module")
def client():
    app = create_manager()
    app.testing = True
    return app.test_client()


def form_data(response):
    assert response.status_code == 200
    tree = html.fromstring(response.get_data(as_text=True))
    data = {"token": tree.xpath('//input[@name="token"]/@value')[0]}
    for i, article in enumerate(tree.xpath("//article")):
        data[f"choice{i}"] = "0"
        data[f"edit{i}"] = article.xpath("./label/textarea")[0].text or ""
    return tree, data


def reopen(client, form):
    response = client.post("/export", data=form)
    assert response.status_code == 200
    book = load_workbook(BytesIO(response.data))
    assert book.sheetnames == ["Подбор замен"]
    return book.active


def test_batch_roundtrip(client):
    source = next((ROOT / "data").glob("2023*.xlsx"))
    original = source.read_bytes()
    response = client.post("/", data={"file": (BytesIO(original), source.name)})
    tree, data = form_data(response)
    assert len(tree.xpath("//article")) == 80
    data["edit0"] = "=проверено вручную"
    sheet = reopen(client, data)
    assert sheet.max_row == 81
    assert sheet["K2"].data_type == "s" and sheet["K2"].value == data["edit0"]
    assert sheet["L2"].value == "Да"
    book = load_workbook(BytesIO(original), read_only=True, data_only=True)
    expected = [(i, *r[4:8]) for i, r in enumerate(book["Расчет НМЦ"].values, 1)
                if i > 2 and r[7]]
    assert [r[:5] for r in list(sheet.values)[1:]] == expected
    assert source.read_bytes() == original


def test_select_second(client):
    assert client.get("/").status_code == 200
    query = "Труба бесшовная группа 2 159х8 К52"
    tree, data = form_data(client.post("/", data={"query": query}))
    variants = tree.xpath("//article//input/@data-text")
    assert len(variants) >= 2
    data.update(choice0="1", edit0=variants[1])
    row = list(reopen(client, data).values)[1]
    assert row[5] == variants[0]
    assert row[9:12] == (2, variants[1], "Нет")


def test_review_and_invalid_input(client):
    tree, form = form_data(client.post("/", data={"query": "Болт М10"}))
    assert "Требует проверки" in tree.text_content()
    assert reopen(client, form)["M2"].value == "На ручную проверку"
    assert client.post("/", data={"file": (BytesIO(b"bad"), "bad.xlsx")}).status_code == 400
    assert client.post("/export", data={"token": "bad"}).status_code == 400


def test_conflict_and_unknown_standard():
    engine = Supplier(read_split("train"))
    result = engine.check("труба бесшовная 159х8 к52", "Труба бесшовная 219х6-К48 ТУ 987654321", 1)
    for reason in ("Диаметр", "Стенка", "Марка", "Стандарт"):
        assert any(r.startswith(reason) for r in result.reasons)


def test_metrics():
    assert compare("abc", ["xyz", "abc"])["em"]
    assert compare("abc", ["xyz", "abcd"])["cer"] == 0.25
    assert compare("", ["abcd"])["cer"] == 1
    assert not compare("ABC", ["abc"])["em"]


def test_acceptance_on_synthetic_data(monkeypatch, tmp_path):
    import json
    import sys
    from scripts import measure

    sample = {"query": "труба бесшовная 159х8 к52", "first": "Труба бесшовная 159х8-К52 ТУ 123"}
    sample["targets"] = sample["references"] = [sample["first"]]
    reads = []

    def fixture_split(name):
        reads.append(name)
        return [sample if name == "train" else dict(sample, query=sample["query"] + " ту 123")]

    monkeypatch.setattr(measure, "read_split", fixture_split)
    monkeypatch.setattr(measure, "OUT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["measure", "--accept"])
    measure.main()
    assert reads == ["train", "test"]
    report = json.loads((tmp_path / "report-test.json").read_text(encoding="utf8"))
    assert report["test"]["supplier"]["hits"] == 1
    assert report["checks"]["above_transfer"] is False


def test_family_and_commercial_terms():
    query = "труба обсадная 139х8"
    answers = ["Труба НКМ 139х8-К ГОСТ 633-80", "Труба обсадная 139х8 цена 100 руб/т"]
    engine = Supplier([dict(query=query, first=answers[0], targets=answers)])
    assert not engine.recommend(query)[0].text


def test_prefer_confirmed_coating():
    query = "труба бесшовная 89х8 с наружным покрытием конструкция №1"
    base = "Труба бесшовная 89х8 ТУ 123"
    complete = base + " с наружным покрытием конструкция №1"
    engine = Supplier([dict(query=query, first=base, targets=[base, complete])])
    first, second = engine.recommend(query)
    assert first.text == complete and not first.reasons
    assert second.reasons and first.confidence == second.confidence
