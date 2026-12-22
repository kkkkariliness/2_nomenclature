"""Локальное приложение менеджера для ТЗ2 RC3."""
from secrets import token_bytes
from zipfile import BadZipFile

from flask import Flask, render_template, request
from itsdangerous import BadData, URLSafeSerializer
from openpyxl.utils.exceptions import InvalidFileException

from app.manager import read_requests, export
from core.supplier import read_split
from core.supplier_rc3 import SupplierRC3


def create_manager():
    app = Flask(__name__)
    app.config.update(MAX_CONTENT_LENGTH=16 * 1024 * 1024, MAX_FORM_MEMORY_SIZE=16 * 1024 * 1024)
    signer = URLSafeSerializer(token_bytes(32))
    engine = SupplierRC3(read_split("train"))

    @app.get("/")
    def home():
        return render_template("manager_rc3.html")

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
                    raise ValueError("Выберите книгу XLSX.")
                items = read_requests(file.stream)
            elif query:
                items = [(1, [None] * 3, query)]
            else:
                raise ValueError("Введите запрос или выберите книгу.")
        except (ValueError, BadZipFile, KeyError, InvalidFileException, OSError, SyntaxError) as error:
            message = str(error) if type(error) is ValueError else "Не удалось открыть книгу XLSX."
            return render_template("manager_rc3.html", error=message), 400
        rows = [dict(number=n, ids=ids, name=name, options=[vars(p) for p in engine.recommend(name)])
                for n, ids, name in items]
        return render_template("manager_rc3.html", rows=rows, token=signer.dumps(rows))

    @app.post("/export")
    def download():
        try:
            return export(signer.loads(request.form["token"]), request.form)
        except (BadData, ValueError, KeyError):
            return render_template("manager_rc3.html", error="Повторите подбор и выберите вариант."), 400

    return app
