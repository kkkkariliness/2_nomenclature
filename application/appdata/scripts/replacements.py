"""Подготовка пар ТЗ2 и оценка первого ответа на валидации."""
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from openpyxl import load_workbook
from sklearn.model_selection import train_test_split

from core.extract import extract_pipe_group, extract_spec
from core.loader import NAME_COLUMN, REPLACEMENTS_COLUMN, split_replacements
from core.normalize import normalize
from core.tfidf_search import TfidfSearcher

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/processed/replacements"
SHEETS = ("НГП", "ОБС, НКТ")
SEED = 42


def query_key(text):
    return re.sub(r"[, ]*или эквивалент[. ]*$", "", normalize(text))


def answer_text(text):
    text = " ".join(text.split()).rstrip(".,:; ")
    text = re.sub(r"(?<=\d)\s*[xXхХ×*]\s*(?=\d)", "х", text)
    return re.sub(r"(?<=[\dА-Я])\s*-?\s*\bТУ\b", " ТУ", text)


def alternatives(raw):
    # В книгах второе название иногда начинается сразу после пробела.
    raw = re.sub(r"(?<!или)\s+(?=Труба (?:обсадная|бесшовная|НКТ)\b)", " или ", " ".join(raw.split()))
    return [answer_text(part) for part in split_replacements(raw)]


def read_pairs():
    folder, = ROOT.parent.glob("Проект*")
    for year in (2022, 2023):
        path = folder / f"{year}год_НГП.xlsx"
        book = load_workbook(path, read_only=True, data_only=True)
        try:
            for sheet in SHEETS:
                rows = book[sheet].values
                if next(rows) != (NAME_COLUMN, REPLACEMENTS_COLUMN):
                    raise ValueError(f"{path.name}, {sheet}: необходимо проверить заголовки")
                for row, (name, raw) in enumerate(rows, 2):
                    if not isinstance(name, str) or not name.strip().startswith("Труб") or not raw:
                        continue
                    variants = alternatives(raw)
                    if not variants or not all(variants):
                        raise ValueError(f"{path.name}, {sheet}, {row}: пустая замена")
                    yield dict(file=path.name, year=year, sheet=sheet, row=row,
                               name=name, raw=raw, query=query_key(name), variants=variants)
        finally:
            book.close()


def group_pairs(pairs):
    by_query = defaultdict(list)
    for pair in pairs:
        by_query[pair["query"]].append(pair)
    groups = []
    for query, rows in sorted(by_query.items()):
        counts = Counter(row["sheet"] for row in rows)
        sheet = max(SHEETS, key=counts.__getitem__)
        latest = max(row["year"] for row in rows)
        # При равенстве частот сохраняем порядок книги и вариантов в ячейке.
        choices = Counter(v for row in rows if row["year"] == latest for v in row["variants"])
        references = sorted({v for row in rows for v in row["variants"]})
        groups.append(dict(query=query, sheet=sheet, references=references,
                           targets=list(choices), first=choices.most_common(1)[0][0]))
    return groups


def partition(groups):
    train, rest = train_test_split(groups, test_size=0.30, random_state=SEED,
                                   stratify=[g["sheet"] for g in groups])
    validation, test = train_test_split(rest, test_size=len(rest) // 2, random_state=SEED,
                                        stratify=[g["sheet"] for g in rest])
    return {"train": train, "validation": validation, "test": test}


def transfer(query, answer):
    spec = extract_spec(query)
    group = extract_pipe_group(query)
    if spec.diameter is not None and spec.wall_thickness is not None:
        size = f"{spec.diameter:g}х{spec.wall_thickness:g}"
        answer = re.sub(r"(?<![\d.,])\d{2,4}(?:[.,]\d+)?х\d{1,2}(?:[.,]\d+)?(?![\d.,]*х)",
                        size, answer, count=1)
    if spec.steel_grade and re.fullmatch(r"К\d{2}", spec.steel_grade):
        answer = re.sub(r"(?<![А-Яа-я])[КK]-?\d{2}(?!\d)", spec.steel_grade, answer, count=1)
    if group is not None:
        answer = re.sub(r"\bИ\d(?=-\d)", f"И{group}", answer, count=1)
        answer = re.sub(r"(?<=-К\d\d-)\d(?= ТУ)", str(group), answer, count=1)
    return answer


def evaluate_validation(train, validation):
    index = {g["query"]: g["first"] for g in train}
    searcher = TfidfSearcher(index)
    results = []
    for group in validation:
        query = group["query"]
        nearest = searcher.search(query, 1)[0].name
        plain = index[nearest]
        moved = transfer(query, plain)
        refs = group["references"]
        results.append(dict(query=query, nearest=nearest, plain=plain, moved=moved,
                            plain_em=plain in refs, moved_em=moved in refs))
    return results


def main():
    pairs = list(read_pairs())
    groups = group_pairs(pairs)
    splits = partition(groups)
    keys = [g["query"] for split in splits.values() for g in split]
    if len(keys) != len(set(keys)) or set(keys) != {p["query"] for p in pairs}:
        raise ValueError("Пересечение выборок или потеря запросов")
    results = evaluate_validation(splits["train"], splits["validation"])
    OUT.mkdir(parents=True, exist_ok=True)
    for name, rows in dict(pairs=pairs, **splits, predictions=results).items():
        path = OUT / f"{name}.jsonl"
        with path.with_suffix(".tmp").open("w", encoding="utf-8", newline="\n") as out:
            for row in rows:
                print(json.dumps(row, ensure_ascii=False), file=out)
        path.with_suffix(".tmp").replace(path)
    print("Группы по листам:", Counter(g["sheet"] for g in groups))
    print(Counter((p["year"], p["sheet"]) for p in pairs))
    print("Пары, запросы, ответы, нормализованные ячейки, отдельные варианты:",
          len(pairs), len({p["name"].strip() for p in pairs}), len({" ".join(p["raw"].split()) for p in pairs}),
          len({tuple(p["variants"]) for p in pairs}), len({v for p in pairs for v in p["variants"]}))
    for name, rows in splits.items():
        print(name, len(rows), Counter(g["sheet"] for g in rows))
    for metric in ("plain_em", "moved_em"):
        hits = sum(row[metric] for row in results)
        print(metric, hits, len(results), f"{hits / len(results):.2%}")


if __name__ == "__main__":
    main()
