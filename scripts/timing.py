"""Обезличенный бланк замера без подсказок и эталонов."""
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation
from sklearn.model_selection import train_test_split

from core.supplier import read_split
from scripts.replacements import OUT, SEED


def main():
    path = OUT / "timing.xlsx"
    if path.exists():
        raise SystemExit("Бланк уже существует. Сохраните заполненную книгу отдельно.")
    rows = read_split("validation")
    selected, _ = train_test_split(rows, train_size=30, random_state=SEED,
                                   stratify=[g["sheet"] for g in rows])
    book = Workbook()
    sheet = book.active
    sheet.title = "Замер"
    sheet.append(["№", "Полное наименование МТР", "Первый режим", "Вручную, с", "С системой, с",
                  "Без правок", "Номер варианта", "Вручную", "С системой", "Примечание"])
    for i, group in enumerate(selected, 1):
        sheet.append([i, group["query"], "Вручную" if i % 2 else "С системой"])
    for column, width in zip("ABCDEFGHIJ", [6, 65, 20, 17, 18, 16, 20, 40, 40, 30]):
        sheet.column_dimensions[column].width = width
    for row in sheet.iter_rows():
        sheet.row_dimensions[row[0].row].height = 74
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="center")
            if cell.row == 1:
                cell.fill = PatternFill("solid", fgColor="134653")
                cell.font = Font(color="FFFFFF", bold=True)
            elif cell.column >= 4:
                cell.fill = PatternFill("solid", fgColor="E7F4F4")
    sheet.freeze_panes = "C2"
    check = DataValidation(type="list", formula1='"Да,Нет"', showErrorMessage=True)
    sheet.add_data_validation(check)
    check.add("F2:F31")
    seconds = DataValidation(type="decimal", operator="greaterThan", formula1="0", showErrorMessage=True)
    sheet.add_data_validation(seconds)
    seconds.add("D2:E31")
    sheet["H33"] = "Ускорение, раз"
    sheet["I33"] = '=IF(COUNTIF(D2:E31,">0")=60,SUM(D2:D31)/SUM(E2:E31),"")'
    sheet["H34"] = "Принято без правок"
    sheet["I34"] = '=IF(COUNTA(F2:F31)=30,COUNTIF(F2:F31,"Да")/30,"")'
    sheet["I34"].number_format = "0.0%"
    sheet["I33"].number_format = "0.00"
    book.save(path)
    with path.open("rb") as stream:
        saved = load_workbook(stream)
        assert len({saved.active[f"B{i}"].value for i in range(2, 32)}) == 30
        assert saved.active["I33"].data_type == "f"


if __name__ == "__main__":
    main()
