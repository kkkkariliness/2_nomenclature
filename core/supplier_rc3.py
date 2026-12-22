"""Эксперименты RC3. Только перестановка готовых вариантов RC2."""
import re
from dataclasses import replace

from core.extract import extract_spec
from core.supplier import MIN_SIMILARITY, SIZE_TEXT, THREAD, Supplier, adapt, standards
from scripts.replacements import query_key


def size(spec):
    return spec.diameter, spec.wall_thickness


def features(query, text, original_sizes):
    wanted, actual = extract_spec(query), extract_spec(text)
    answer = text.lower().replace("ё", "е")
    directions = ("наружн", "внутренн")
    coating = int(("покрыт" in query) == ("покрыт" in answer))
    if "покрыт" in query and "покрыт" in answer:
        coating += int(all((key in query) == (key in answer) for key in directions))
    return dict(
        size=int(None not in size(wanted) and size(wanted) in original_sizes),
        material=int(bool(wanted.steel_grade) and actual.steel_grade == wanted.steel_grade),
        standard=len(standards(query) & standards(text)),
        coating=coating,
        coupling="муфт" in query and "муфт" in answer,
        codes=standards(query) & standards(text),
        threads={t.upper() for t in THREAD.findall(query)} & {t.upper() for t in THREAD.findall(text)},
        pipe_type=bool(wanted.pipe_type and wanted.pipe_type == actual.pipe_type),
    )


CRITERIA = ("size", "material", "standard")


def rerank(query, proposals, evidence, keys=CRITERIA, *, complete=True):
    """Stable order on ties. Do not trade known material or thread for a better size."""
    first = proposals[0]
    if not first.reasons or len(proposals) == 1:
        return proposals
    base = evidence[first.text]

    def score(p):
        current = evidence[p.text]
        if (len(p.text) > 2 * len(query) or len(p.reasons) > len(first.reasons)
                or any(current[k] < base[k] for k in ("material", "coating", "pipe_type", "coupling"))
                or not current["codes"] >= base["codes"]
                or not current["threads"] >= base["threads"]):
            return 0
        # A longer substitute under another standard can carry order-specific clauses.
        if current["standard"] > base["standard"] and (
                len(p.text) > len(first.text) or p.confidence < first.confidence):
            return 0
        gain = sum(current[k] - base[k] for k in keys)
        if (complete and not p.reasons and p.confidence >= first.confidence
                and current["pipe_type"] and not base["pipe_type"]):
            gain += 1
        return gain

    winner = max(proposals, key=score)
    return [winner] + [p for p in proposals if p is not winner]


def review_grade(query, proposal):
    """A matching steel grade does not guarantee its numeric suffix was retained."""
    grade = extract_spec(query).steel_grade
    if not grade or not re.match(r"\d{2}[а-я]", grade, re.I):
        return proposal
    detail = re.search(rf"(?<!\w){re.escape(grade)}(?:-\d+)+(?!\w)", query, re.I)
    if detail and not re.search(rf"(?<!\w){re.escape(detail[0])}(?!\w|-\d)",
                                query_key(proposal.text), re.I):
        why = "Проверьте числовое уточнение марки " + detail[0].upper()
        return replace(proposal, reasons=[*proposal.reasons, why])
    return proposal


class SupplierRC3(Supplier):
    def evidence(self, query, proposals):
        originals = {p.text: set() for p in proposals}
        for hit in self.index.search(query, 8):
            if hit.score < MIN_SIMILARITY:
                break
            for source in self.rows[hit.name]["targets"]:
                text = self.format_size(adapt(query, source))
                if text in originals:
                    originals[text].add(size(extract_spec(source)))
        return {text: features(query, text, sizes) for text, sizes in originals.items()}

    def conflicting_standards(self, query):
        required = standards(query)
        if not required:
            return False
        template = SIZE_TEXT.sub("#", query, count=1)
        outcomes = set()
        for hit in self.index.search(query, 8):
            if SIZE_TEXT.sub("#", hit.name, count=1) == template:
                outcomes.add(required <= standards(self.rows[hit.name]["first"]))
        return len(outcomes) > 1

    def refine(self, query, proposals):
        checked = [review_grade(query, p) for p in proposals]
        if checked[0].reasons and len(checked) > 1:
            checked = rerank(query, checked, self.evidence(query, checked))
        if not checked[0].reasons and self.conflicting_standards(query):
            why = "В сходных заказах с другими размерами менялся стандарт поставки"
            checked[0] = replace(checked[0], reasons=[why])
        return checked

    def recommend(self, raw):
        return self.refine(query_key(raw), super().recommend(raw))
