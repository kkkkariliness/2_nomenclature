"""Справочное сравнение на уже использованной выборке RC2."""
import json
from core.supplier import read_split
from core.supplier_rc3 import SupplierRC3
from scripts.measure import compare, evaluate, summary
from scripts.verify_rc2 import ROOT, digest, prediction_hash


def main():
    docs = ROOT / "docs"
    for manifest in ("rc3.json", "rc2.json"):
        for path, sha in json.loads((docs / manifest).read_text(encoding="utf8"))["sha256"].items():
            if digest((ROOT / path).read_bytes()) != sha:
                raise RuntimeError("Изменился файл " + path)
    original = docs / "acceptance-rc2/report-test.json"
    old = json.loads(original.read_text(encoding="utf8"))
    train, held = read_split("train"), read_split("test")
    rows = evaluate(train, held)
    if len(rows) != 75 or rows != old["details"] or summary(rows) != old["test"]:
        raise RuntimeError("Не воспроизвелись результаты RC2")
    model = SupplierRC3(train)
    new = []
    for row in rows:
        p = model.recommend(row["query"])[0]
        new.append(dict(text=p.text, reasons=p.reasons, **compare(p.text, row["references"])))
    result = dict(status="Справочно на прежнем тесте RC2. Независимой приёмки RC3 не было.",
                  original_sha256=digest(original.read_bytes()), rc3_predictions_sha256=prediction_hash(new),
                  rc2=old["test"]["supplier"], transfer=old["test"]["transfer"],
                  rc3=summary([{"supplier": p} for p in new])["supplier"],
                  fixed=sum(p["em"] and not r["supplier"]["em"] for p,r in zip(new,rows)),
                  lost=sum(not p["em"] and r["supplier"]["em"] for p,r in zip(new,rows)))
    text = json.dumps(result, ensure_ascii=False, indent=2)
    (docs / "rc3-reference-only.json").write_text(text + "\n", encoding="utf8")
    print(text)


if __name__ == "__main__":
    main()