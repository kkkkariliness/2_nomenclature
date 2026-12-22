"""Reproduce RC3 using only the two development files. No acceptance mode."""
import json
import platform
from importlib.metadata import version

from sklearn.model_selection import StratifiedGroupKFold

from core.supplier import Supplier, read_split
from core.supplier_rc3 import CRITERIA, SupplierRC3, rerank
from scripts.measure import compare, evaluate, summary
from scripts.replacements import ROOT, SEED, query_key
from scripts.verify_rc2 import MANIFEST, digest, prediction_hash

SNAPSHOT = ROOT / "docs/rc3.json"
FILES = ["docs/rc2.json", "core/supplier_rc3.py", "scripts/measure_rc3.py",
         "tests/test_rc3.py"]
MODES = (*CRITERIA, "combined", "rc3")


def check_groups(train, held):
    keys = [g["query"] for g in train + held]
    if len(set(keys)) != len(keys) or any(query_key(k) != k for k in keys):
        raise ValueError("Повтор или ненормализованный запрос")


def folds(dev):
    cv = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=SEED)
    for fit, hold in cv.split(dev, [g["sheet"] for g in dev], [g["query"] for g in dev]):
        yield [dev[i] for i in fit], [dev[i] for i in hold]


def evaluate_split(train, held, expected):
    check_groups(train, held)
    rows = evaluate(train, held)
    if summary(rows) != expected:
        raise ValueError("Не воспроизведены базовые методы RC2")
    original_hash = prediction_hash(rows)
    model = SupplierRC3(train)
    for row in rows:
        q = row["query"]
        options = Supplier.recommend(model, q)
        evidence = model.evidence(q, options)
        for key in MODES:
            if key == "rc3":
                p = model.recommend(q)[0]
            else:
                criteria = CRITERIA if key == "combined" else (key,)
                p = rerank(q, options, evidence, criteria, complete=False)[0]
            row[key] = dict(text=p.text, reasons=p.reasons, **compare(p.text, row["references"]))
    return rows, original_hash


def report(rows):
    result = {k: summary([{"supplier": r[k]} for r in rows])["supplier"]
              for k in ("transfer", "supplier", *MODES)}
    pairs = [(r["supplier"], r["rc3"]) for r in rows]
    result["changes"] = dict(
        answers=sum(a["text"] != b["text"] for a, b in pairs),
        fixed=sum(not a["em"] and b["em"] for a, b in pairs),
        lost=sum(a["em"] and not b["em"] for a, b in pairs),
        improved=sum(b["cer"] < a["cer"] for a, b in pairs),
        worsened=sum(b["cer"] > a["cer"] for a, b in pairs),
        added_flags=sum(not a["reasons"] and bool(b["reasons"]) for a, b in pairs),
        removed_flags=sum(bool(a["reasons"]) and not b["reasons"] for a, b in pairs))
    result["sha256"] = prediction_hash(rows)
    return result


def reproduce():
    manifest = json.loads(MANIFEST.read_text(encoding="utf8"))
    if platform.python_version() != manifest["python"] or any(
            version(k) != v for k, v in manifest["packages"].items()):
        raise RuntimeError("Окружение отличается от RC2")
    allowed = {"data/processed/replacements/" + s + ".jsonl" for s in ("train", "validation")}
    for name, sha in manifest["sha256"].items():
        if name.startswith("data/") and name not in allowed:
            raise ValueError("Доступ только к разработке")
        if digest((ROOT / name).read_bytes()) != sha:
            raise RuntimeError("Нарушена фиксация RC2 " + name)
    train, val = read_split("train"), read_split("validation")
    expected = manifest["expected"]
    rows, original = evaluate_split(train, val, expected["validation"])
    if original != expected["predictions"]:
        raise RuntimeError("Изменились ответы RC2")
    dev = train + val
    all_rows, parts = [], []
    for (fit, held), target in zip(folds(dev), expected["folds"], strict=True):
        fold, _ = evaluate_split(fit, held, target)
        parts.append(report(fold))
        all_rows.extend(fold)
    if sorted(r["query"] for r in all_rows) != sorted(g["query"] for g in dev):
        raise ValueError("Неполное покрытие групп")
    if summary(all_rows) != expected["cv"]:
        raise ValueError("Не совпали итоги RC2")
    return dict(candidate="TZ2-RC3", sha256={k: digest((ROOT / k).read_bytes()) for k in FILES},
                seed=SEED, criteria=list(CRITERIA), validation=report(rows), folds=parts,
                cv=report(all_rows))


if __name__ == "__main__":
    result = reproduce()
    if result != json.loads(SNAPSHOT.read_text(encoding="utf8")):
        raise SystemExit("Расхождение с сохранённой RC3")
    for split in ("validation", "cv"):
        print(split, result[split]["rc3"])
    print("RC2, RC3, контрольные суммы и пять разбиений совпали.")
