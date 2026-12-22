"""Локальная оболочка импорта. Модели и шаблоны результатов остаются неизменными."""
import csv
from io import BytesIO, StringIO
from secrets import token_bytes
from zipfile import ZipFile

from flask import Flask, render_template, request, send_file
from itsdangerous import BadData, URLSafeSerializer
from openpyxl import load_workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.utils import get_column_letter

from app.manager import IDS, NAME_COLUMN, Supplier, export, read_requests, read_split
from scripts.replacements import ROOT


class InputError(ValueError):
    pass


def clean(value):
    if isinstance(value, str):
        return ILLEGAL_CHARACTERS_RE.sub("", value)
    if isinstance(value, list):
        return [clean(item) for item in value]
    if isinstance(value, tuple):
        return tuple(clean(item) for item in value)
    if isinstance(value, dict):
        return {key: clean(item) for key, item in value.items()}
    return value


def parse(file, form):
    if file and file.filename.lower().endswith(".csv"):
        raw = file.read()
        if not raw.strip() or b"\0" in raw:
            raise InputError("Пустой или двоичный CSV.")
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp1251")
        sep = form.get("separator")
        if not sep:
            try:
                sep = csv.Sniffer().sniff(text[:8192], delimiters=";,\t|").delimiter
            except csv.Error:
                sep = next((c for c in ";\t|," if c in text.splitlines()[0]), ";")
        sep = "\t" if sep == "tab" else sep
        if sep not in (";", ",", "\t", "|"):
            raise InputError("Необходимо проверить разделитель CSV.")
        values = list(csv.reader(StringIO(text, newline=""), delimiter=sep, strict=True))
        return select_rows(values, ["CSV"], "CSV", form)
    if not file or not file.filename.lower().endswith(".xlsx"):
        raise InputError("Необходимо выбрать файл XLSX или CSV.")
    with ZipFile(file.stream) as archive:
        if sum(x.file_size for x in archive.infolist()) > 64 * 1024**2:
            raise InputError("Книга после распаковки превышает 64 МБ.")
    book = load_workbook(file.stream, read_only=True, data_only=True, keep_links=False)
    try:
        sheets = [s.title for s in book.worksheets]
        default = "Расчет НМЦ" if "Расчет НМЦ" in sheets else book.active.title
        name = form.get("sheet") or default
        if name not in sheets:
            raise InputError("Необходимо выбрать лист с таблицей.")
        sheet = book[name]
        if (sheet.max_row or 0) * (sheet.max_column or 0) > 3000000:
            raise InputError("Необходимо скопировать нужную таблицу на отдельный лист без лишнего форматирования.")
        values = list(sheet.values)
        return select_rows(values, sheets, name, form)
    finally:
        book.close()


def select_rows(values, sheets, name, form):
    width = max((len(r) for r in values), default=0)
    def label(v):
        return clean(" ".join(str(v).split())) if v is not None else ""
    matches = [(n, i) for n, r in enumerate(values[:10], 1)
               for i, v in enumerate(r) if label(v) == NAME_COLUMN]
    header = int(form.get("header") or (matches[0][0] if matches else 1))
    if header < 0:
        raise InputError("Для списка без заголовков необходимо указать 0.")
    labels = list(map(label, values[header-1])) if 0 < header <= len(values) else []
    labels.extend([""] * (width - len(labels)))
    columns = [f"{get_column_letter(i)} · {v or 'без заголовка'}"
               for i, v in enumerate(labels, 1)]
    default_col = labels.index(NAME_COLUMN) if NAME_COLUMN in labels else next(
        (i for i, v in enumerate(labels) if v), 0)
    col = int(form.get("column") or default_col + 1)
    if col < 1 or (width and col > width):
        raise InputError("Необходимо выбрать существующий столбец.")
    ids = [labels.index(k) if k in labels else None for k in IDS]
    items = []
    for n, row in enumerate(values[header:], header + 1):
        value = clean(row[col-1] if col <= len(row) else None)
        if isinstance(value, str) and value.strip():
            codes = clean([row[i] if i is not None and i < len(row) else None for i in ids])
            items.append((n, codes, value))
    return dict(sheets=sheets, sheet=name, header=header, columns=columns, column=col,
                count=len(items), sample=[[n, v[:250]] for n, _, v in items[:6]]), items


def create_manager():
    app = Flask(__name__)
    app.config.update(MAX_CONTENT_LENGTH=16*1024**2, MAX_FORM_MEMORY_SIZE=16*1024**2)
    engine = Supplier(read_split("train"))
    signer = URLSafeSerializer(token_bytes(32))

    def entry(error=None):
        return render_template("defense.html", error=error)

    @app.errorhandler(413)
    def too_large(_):
        return entry("Размер загрузки превышает 16 МБ."), 413

    @app.get("/")
    def home():
        return entry()

    @app.post("/")
    @app.post("/preview")
    def process():
        preview = request.path == "/preview"
        source = None
        try:
            file = request.files.get("file")
            query = request.form.get("query", "")
            if preview or (file and not request.form.get("example")):
                info, items = parse(file, request.form)
                if preview:
                    return info
                if not items:
                    raise InputError("Под заголовком нет текстовых позиций.")
                source = [info["sheet"], get_column_letter(info["column"]), info["header"]]
            elif request.form.get("example") == "2023":
                with (ROOT / "data/2023год_НГП.xlsx").open("rb") as stream:
                    items = read_requests(stream)
            elif query.strip():
                items = []
                for n, line in enumerate(query.splitlines(), 1):
                    value = clean(line).strip()
                    if value:
                        items.append((n, [None]*3, value))
            else:
                raise InputError("Необходимо ввести запрос или выбрать книгу.")
            if not items:
                raise InputError("Нет текстовых позиций после удаления запрещённых символов.")
            items = clean(items)
        except Exception as exc:
            message = str(exc) if isinstance(exc, InputError) else "Необходимо проверить файл XLSX или CSV, лист и номера строк и столбцов."
            return (dict(error=message) if preview else entry(message)), 400
        rows = [dict(number=n, ids=ids, name=v, options=[vars(p) for p in engine.recommend(v)])
                for n, ids, v in items]
        return render_template("manager.html", rows=rows, token=signer.dumps([source, rows]))

    @app.post("/export")
    def download():
        try:
            source, rows = signer.loads(request.form["token"])
            form = {key: clean(value) for key, value in request.form.items()}
            response = export(clean(rows), form)
        except (BadData, ValueError, KeyError):
            return entry("Необходимо повторить подбор и выбрать вариант."), 400
        if not source:
            return response
        response.direct_passthrough = False
        book = load_workbook(BytesIO(response.get_data()))
        response.close()
        sheet = book.active
        source = clean(source)
        for n, values in enumerate([["Лист", "Столбец", "Строка заголовков"]] + [source]*len(rows), 1):
            for col, value in enumerate(values, 17):
                cell = sheet.cell(n, col, value)
                if isinstance(value, str):
                    cell.data_type = "s"
        sheet.auto_filter.ref = sheet.dimensions
        out = BytesIO()
        book.save(out)
        out.seek(0)
        return send_file(out, download_name="Замены.xlsx", as_attachment=True)

    return app
