"""Локальное приложение менеджера для ТЗ2."""
from io import BytesIO
from secrets import token_bytes
from zipfile import BadZipFile, ZipFile

from flask import Flask, render_template, request, send_file
from itsdangerous import BadData, URLSafeSerializer
from openpyxl import Workbook, load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from core.loader import NAME_COLUMN
from core.supplier import Supplier, read_split

IDS = ("ID лота", "Поз. лота", "Код МТР")
HEADERS = ["Строка", *IDS, NAME_COLUMN, "Предложение", "Сходство запросов", "Требует проверки",
           "Причина", "Вариант", "Окончательная формулировка", "Исправлено", "Действие",
           "Выбранная замена", "Сходство для выбора", "Причина проверки выбора"]


def read_requests(stream):
    with ZipFile(stream) as archive:
        if sum(item.file_size for item in archive.infolist()) > 64 * 1024 * 1024:
            raise ValueError("Размер данных в книге превышает 64 МБ.")
    book = load_workbook(stream, read_only=True, data_only=True)
    try:
        sheet = book["Расчет НМЦ"] if "Расчет НМЦ" in book.sheetnames else book.active
        rows = enumerate(sheet.values, 1)
        for number, row in rows:
            labels = {" ".join(str(cell).split()): i for i, cell in enumerate(row)}
            if NAME_COLUMN in labels:
                break
            if number >= 10:
                raise ValueError(f"Нужен столбец «{NAME_COLUMN}».")
        else:
            raise ValueError(f"Нужен столбец «{NAME_COLUMN}».")
        requests = []
        for number, row in rows:
            name = row[labels[NAME_COLUMN]]
            if isinstance(name, str) and name.strip():
                ids = [row[labels[key]] if key in labels else None for key in IDS]
                requests.append((number, ids, name))
        if not requests:
            raise ValueError("В книге нет текстовых позиций.")
        return requests
    finally:
        book.close()


def export(rows, form):
    book = Workbook()
    sheet = book.active
    sheet.title = "Подбор замен"
    sheet.append(HEADERS)
    for i, row in enumerate(rows):
        choices = row["options"]
        selected = int(form[f"choice{i}"])
        if not 0 <= selected < len(choices):
            raise ValueError("Неизвестный вариант")
        first, option = choices[0], choices[selected]
        final = form[f"edit{i}"].strip()
        changed = final != option["text"]
        action = "Исправлено" if changed else "Выбран вариант" if selected else "Принято"
        if not final:
            action = "На ручную проверку"
        sheet.append([row["number"], *row["ids"], row["name"], first["text"], first["confidence"],
                      "Да" if first["reasons"] else "Нет", " | ".join(first["reasons"]),
                      selected + 1, final, "Да" if changed else "Нет", action, option["text"],
                      option["confidence"], " | ".join(option["reasons"])])
        for col in ("G", "O"):
            sheet[f"{col}{sheet.max_row}"].number_format = "0%"
        for cell in sheet[sheet.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = "s"
    sheet.freeze_panes = "F2"
    sheet.auto_filter.ref = sheet.dimensions
    for col in "EFIK":
        sheet.column_dimensions[col].width = 64
    output = BytesIO()
    book.save(output)
    output.seek(0)
    return send_file(output, download_name="Замены.xlsx", as_attachment=True,
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


def create_manager():
    app = Flask(__name__)
    app.config.update(MAX_CONTENT_LENGTH=16 * 1024 * 1024, MAX_FORM_MEMORY_SIZE=16 * 1024 * 1024)
    signer = URLSafeSerializer(token_bytes(32))
    engine = Supplier(read_split("train"))

    @app.get("/")
    def home():
        return render_template("manager.html")

    @app.post("/")
    def process():
        file = request.files.get("file")
        query = request.form.get("query", "").strip()
        try:
            if request.form.get("example") == "2023":
                from scripts.replacements import ROOT
                with (ROOT / "data/2023год_НГП.xlsx").open("rb") as stream:
                    items = read_requests(stream)
            elif file and file.filename:
                if not file.filename.lower().endswith(".xlsx"):
                    raise ValueError("Необходимо выбрать книгу XLSX.")
                items = read_requests(file.stream)
            elif query:
                items = [(1, [None] * 3, query)]
            else:
                raise ValueError("Необходимо ввести запрос или выбрать книгу.")
        except (ValueError, BadZipFile, KeyError, InvalidFileException, OSError, SyntaxError) as error:
            message = str(error) if type(error) is ValueError else "Не удалось открыть книгу XLSX."
            return render_template("manager.html", error=message), 400
        rows = [dict(number=n, ids=ids, name=name, options=[vars(p) for p in engine.recommend(name)])
                for n, ids, name in items]
        return render_template("manager.html", rows=rows, token=signer.dumps(rows))

    @app.post("/export")
    def download():
        try:
            return export(signer.loads(request.form["token"]), request.form)
        except (BadData, ValueError, KeyError):
            return render_template("manager.html", error="Необходимо повторить подбор и выбрать вариант."), 400

    return app


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=5022)
    create_manager().run(host="127.0.0.1", port=parser.parse_args().port)
