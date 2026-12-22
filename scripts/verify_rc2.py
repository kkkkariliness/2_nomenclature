"""Проверка зафиксированной версии ТЗ2 только на данных разработки."""
import hashlib
import json
import platform
from importlib.metadata import version
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "docs" / "rc2.json"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def prediction_hash(rows):
    encoded = json.dumps(rows, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return digest(encoded.encode())


def main():
    manifest = json.loads(MANIFEST.read_text(encoding="utf8"))
    changed = [name for name, expected in manifest["sha256"].items()
               if not (ROOT / name).is_file() or digest((ROOT / name).read_bytes()) != expected]
    if changed:
        raise SystemExit("Отличаются файлы: " + ", ".join(changed))
    if platform.python_version() != manifest["python"]:
        raise SystemExit("Проверьте версию Python")
    for package, expected in manifest["packages"].items():
        if version(package) != expected:
            raise SystemExit("Проверьте версию " + package)

    from core.supplier import read_split
    from scripts.measure import cross_validate, evaluate, summary

    train, validation = read_split("train"), read_split("validation")
    results = evaluate(train, validation)
    folds, pooled = cross_validate(train + validation)
    measured = dict(validation=summary(results), folds=folds, cv=pooled,
                    predictions=prediction_hash(results))
    for key, value in measured.items():
        if value != manifest["expected"][key]:
            raise SystemExit("Расхождение с зафиксированной версией: " + key)
    print("ТЗ2 RC2: контрольные суммы, прогнозы и пять разбиений совпали.")
    for split in ("validation", "cv"):
        for method in ("supplier", "transfer"):
            print(split, method, measured[split][method])


if __name__ == "__main__":
    main()
