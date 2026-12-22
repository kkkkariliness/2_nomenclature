"""Оценка на разработке. Отложенная выборка доступна только с --accept."""
import argparse
import json
import time

from rapidfuzz.distance import Levenshtein
from sacrebleu.metrics import CHRF
from sklearn.model_selection import StratifiedGroupKFold

from core.supplier import Supplier, adapt, read_split
from scripts.replacements import OUT, SEED, query_key, transfer

CHRF_METRIC = CHRF()


def compare(text, refs):
    ref = min(refs, key=lambda r: (Levenshtein.distance(text, r), r))
    return dict(em=text in refs, cer=Levenshtein.distance(text, ref) / len(ref),
                chrf=max(CHRF_METRIC.sentence_score(text, [r]).score for r in refs))


def evaluate(train, held, neural=None):
    seen = set()
    for group in train + held:
        key = query_key(group["query"])
        if key != group["query"] or key in seen:
            raise ValueError("Повтор или ненормализованный ключ выборки")
        seen.add(key)
    engine = Supplier(train)
    rows = []
    for group in held:
        query, refs = group["query"], group["references"]
        hit = engine.index.search(query, 1)[0]
        original = engine.rows[hit.name]["first"]
        proposals = {"tfidf": engine.check(query, original, hit.score),
                     "transfer": engine.check(query, transfer(query, original), hit.score),
                     "extended": engine.check(query, adapt(query, original), hit.score),
                     "supplier": engine.recommend(query)[0]}
        if neural is not None:
            proposals["gru"] = engine.check(query, neural[query], hit.score)
        result = dict(query=query, references=refs, nearest=hit.name)
        for key, proposal in proposals.items():
            result[key] = dict(text=proposal.text, reasons=proposal.reasons,
                               **compare(proposal.text, refs))
        rows.append(result)
    return rows


def summary(rows):
    report = {}
    for method in ("tfidf", "transfer", "extended", "supplier", "gru"):
        if method not in rows[0]:
            continue
        scores = [row[method] for row in rows]
        errors = [s for s in scores if not s["em"]]
        detected = sum(bool(s["reasons"]) for s in errors)
        false = sum(bool(s["reasons"]) and s["em"] for s in scores)
        correct = len(scores) - len(errors)
        count = len(rows)
        report[method] = dict(n=count, hits=count - len(errors),
                              em=round(100 * (1 - len(errors) / count), 2),
                              cer=round(100 * sum(s["cer"] for s in scores) / count, 2),
                              chrf=round(sum(s["chrf"] for s in scores) / count, 2),
                              flagged=sum(bool(s["reasons"]) for s in scores),
                              false_flags=false, fpr=round(100 * false / correct, 2) if correct else None,
                              caught=detected, recall=round(100 * detected / len(errors), 2) if errors else None)
    return report


def cross_validate(dev):
    folds = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=SEED)
    rows, reports = [], []
    for fit, hold in folds.split(dev, [g["sheet"] for g in dev], [g["query"] for g in dev]):
        scored = evaluate([dev[i] for i in fit], [dev[i] for i in hold])
        rows.extend(scored)
        reports.append(summary(scored))
    return reports, summary(rows)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--accept", action="store_true", help="Открыть итоговый тест")
    args = parser.parse_args()
    start = time.perf_counter()
    train = read_split("train")
    split = "test" if args.accept else "validation"
    held = read_split(split)
    neural_file = OUT / "char-validation.json"
    neural = None
    if not args.accept and neural_file.exists():
        neural = json.loads(neural_file.read_text(encoding="utf8"))
    results = evaluate(train, held, neural)
    report = {split: summary(results)}
    metrics = report[split]
    method = metrics["supplier"]
    report["checks"] = {
        "em": method["hits"] / method["n"] >= 0.55,
        "above_transfer": method["hits"] > metrics["transfer"]["hits"],
        "cer": sum(row["supplier"]["cer"] for row in results) / len(results) <= 0.15,
        "review": method["caught"] * 2 >= method["n"] - method["hits"] if method["n"] > method["hits"] else None,
    }
    if not args.accept:
        report["folds"], report["cv"] = cross_validate(train + held)
    report["seconds"] = round(time.perf_counter() - start, 2)
    print(json.dumps({k: v for k, v in report.items() if k != "folds"}, indent=2))
    report["details"] = results
    (OUT / f"report-{split}.json").write_text(json.dumps(report, ensure_ascii=False, indent=2),
                                              encoding="utf8")


if __name__ == "__main__":
    main()
