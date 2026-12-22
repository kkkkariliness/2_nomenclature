from io import BytesIO
import re
import csv
from io import StringIO

import pytest
from openpyxl import load_workbook
from app.defense import create_manager


@pytest.mark.parametrize("rc3", [False, True])
def test_lists(rc3):
    client = create_manager(rc3).test_client()
    q = "Труба бесшовная группа 2 159х8 К52"
    other = "Труба, 108х4; ГОСТ"
    for enc in ("utf-8-sig", "utf-8", "cp1251"):
        for sep in (",", ";", "\t", "|"):
            buf = StringIO()
            csv.writer(buf, delimiter=sep).writerows([["№","Запрос"],["1",q],[],["3",other]])
            def upload():
                return dict(file=(BytesIO(buf.getvalue().encode(enc)), "пример.csv"), column="2")
            info = client.post("/preview", data=upload()).json
            assert info["sample"] == [[2,q],[4,other]]
    for data, numbers in [(upload(), [2,4]), (dict(query=q+"\r\n\r\n"+other), [1,3])]:
        page = client.post("/", data=data)
        token = re.search('name="token" value="([^"]+)"', page.text)[1]
        response = client.post("/export", data=dict(token=token,choice0="0",choice1="0",
                                                     edit0="Правка",edit1=""))
        s = load_workbook(BytesIO(response.data)).active
        assert [s["A2"].value,s["A3"].value] == numbers
        assert s["K2"].value == "Правка" and s["E3"].value == other
    for raw in (b"",b"abc\0def",b'a;"broken'):
        assert client.post("/preview",data={"file":(BytesIO(raw),"bad.csv")}).status_code==400
    assert client.post("/preview",data=dict(file=(BytesIO(b"first\nsecond"),"a.csv"),
                       header="0", separator=";")).json["count"]==2


@pytest.mark.parametrize("rc3", [False, True])
@pytest.mark.parametrize("source", ["csv", "paste"])
def test_control_characters(rc3, source):
    client = create_manager(rc3).test_client()
    q = "Труба бесшовная группа 2 159х8 К52"
    dirty = "\x01" + q[:10] + "\x08" + q[10:] + "\x01"

    def input_data():
        if source == "paste":
            return dict(query=dirty)
        raw = "Код МТР;Запрос\nA\x01;" + dirty + "\n"
        return dict(file=(BytesIO(raw.encode("cp1251")), "control.csv"), column="2")

    if source == "csv":
        preview = client.post("/preview", data=input_data())
        assert preview.status_code == 200
        assert preview.json["sample"] == [[2, q]]
    page = client.post("/", data=input_data())
    assert page.status_code == 200
    token = re.search('name="token" value="([^"]+)"', page.text)[1]
    response = client.post("/export", data=dict(
        token=token, choice0="0", edit0="Итог\x01 \x08правка"))
    assert response.status_code == 200
    sheet = load_workbook(BytesIO(response.data)).active
    assert sheet["E2"].value == q
    assert sheet["K2"].value == "Итог правка"
    assert sheet["D2"].value == ("A" if source == "csv" else None)
    assert client.post("/", data=dict(query="\x01\x08")).status_code == 400
