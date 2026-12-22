import re
import json
from hashlib import sha256
from io import BytesIO

import pytest
from openpyxl import Workbook, load_workbook

from app.defense import create_manager, NAME_COLUMN, ROOT


def upload(book, **fields):
    data = BytesIO()
    book.save(data)
    data.seek(0)
    return dict(file=(data, "Учебная.xlsx"), **fields)


def test_checksums():
    for version in ("rc2", "rc3"):
        meta = json.loads((ROOT / f"docs/{version}.json").read_bytes())
        for name, digest in meta["sha256"].items():
            assert sha256((ROOT / name).read_bytes()).hexdigest() == digest, name


def test_current_launch_instructions():
    for path in (ROOT / "README.md", ROOT / "docs/manager.md"):
        text = path.read_text(encoding="utf8")
        assert "Запустить ТЗ2.cmd" in text, path
        assert "python -m app.manager" not in text, path


@pytest.mark.parametrize("rc3", [False, True])
def test_live(rc3):
    app = create_manager(rc3)
    app.testing = True
    client = app.test_client()
    assert ("RC3" if rc3 else "RC2") in client.get("/").text
    q = "Труба бесшовная группа 2 159х8 К52"
    assert 'name="edit0"' in client.post("/", data=dict(query=q)).text
    book = Workbook()
    book.active.title = "Обложка"
    s = book.create_sheet("Заявка")
    s.append(["Условия заказа"])
    s["A12"], s["B12"], s["D12"] = "Код МТР", "Описание", "Описание"
    s["A13"], s["D13"] = "001", q
    s["D14"], s["D15"], s["D17"] = " ", 13, "Болт М10"
    s["D19"] = q
    fields = dict(sheet=s.title, header="12", column="4")
    assert client.post("/preview", data=upload(book)).json["sheets"] == ["Обложка", "Заявка"]
    info = client.post("/preview", data=upload(book, **fields)).json
    assert info["sample"] == [[13, q], [17, "Болт М10"], [19, q]]
    assert info["columns"][2] == "C · без заголовка"
    page = client.post("/", data=upload(book, **fields))
    token = re.search('name="token" value="([^"]+)"', page.text)[1]
    result = client.post("/export", data=dict(token=token, choice0="1", choice1="0",
        choice2="0", edit0="Правка", edit1="", edit2="=Текст"))
    out = load_workbook(BytesIO(result.data)).active
    assert [out.cell(i, 1).value for i in range(2, 5)] == [13, 17, 19]
    assert out["D2"].value == "001" and out["J2"].value == 2
    assert out["K2"].value == "Правка" and out["M3"].value == "На ручную проверку"
    assert out["K4"].data_type == "s" and out["K4"].value == "=Текст"
    assert [c.value for c in out[4][16:]] == ["Заявка", "D", 12]
    for patch in [dict(sheet="Нет"), dict(column="2"), dict(header="-1"), dict(column="99")]:
        assert client.post("/", data=upload(book, **(fields | patch))).status_code == 400
    for route in ["/", "/preview"]:
        for name in ["bad.xlsx", "bad.xls"]:
            assert client.post(route, data={"file": (BytesIO(b"bad"), name)}).status_code == 400
    old = book.create_sheet("Расчет НМЦ")
    old["C3"], old["C5"] = NAME_COLUMN, q
    preview = client.post("/preview", data=upload(book)).json
    assert (preview["sheet"], preview["header"], preview["column"]) == (old.title, 3, 3)
    assert 'name="edit0"' in client.post("/", data=upload(book)).text
