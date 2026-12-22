"""Подбор формулировок по обучающей истории замен."""
import json
import re
from collections import defaultdict
from dataclasses import dataclass

from core.extract import CASING, OIL_COUNTRY_TYPES, TUBING, TUBING_HIGH_TIGHT, extract_pipe_group, extract_spec
from core.tfidf_search import TfidfSearcher
from scripts.replacements import OUT, query_key, transfer

STANDARD = re.compile(r"\b(?:ТУ|ГОСТ)(?:\s+Р)?\s*[\d][\w./–-]*", re.I)
SIZE_TEXT = re.compile(r"\d+(?:[.,]\d+)?х\d+(?:[.,]\d+)?")
LETTER = re.compile(r"(?P<size>\d+(?:[.,]\d+)?х\d+(?:[.,]\d+)?-)[ДЕКМЛР](?!\w)")
THREAD = re.compile(r"\b(?:ОТТМ|ОТТГ|ОТТТ|БТС|ВС)\b", re.I)
MIN_SIMILARITY = 0.30
REVIEW_SIMILARITY = 0.85


def read_split(name):
    with (OUT / f"{name}.jsonl").open(encoding="utf8") as file:
        return [json.loads(line) for line in file]


def standards(text):
    return {match.upper().rstrip(".") for match in STANDARD.findall(text)}


@dataclass
class Proposal:
    text: str
    confidence: float
    reasons: list[str]


def family(pipe_type):
    if pipe_type == CASING:
        return "обсадные"
    if pipe_type in (TUBING, TUBING_HIGH_TIGHT):
        return "насосно-компрессорные"
    return "общего назначения" if pipe_type else None


def coating_issues(query, answer):
    if "покрыт" not in query:
        return []
    if "покрыт" not in answer:
        return ["В ответе не указано покрытие"]
    checks = [("внутренн", "внутреннее покрытие"), ("наружн", "наружное покрытие"),
              ("двухслойн", "два слоя"), ("трехслойн", "три слоя")]
    issues = ["Требуется проверить: " + label for word, label in checks if word in query and word not in answer]
    number = re.search(r"конструкци\w*\s*№?\s*(\d+)", query)
    if number and not re.search(rf"конструкци\w*\s*№?\s*{number[1]}\b", answer):
        issues.append("Не подтверждена конструкция №" + number[1])
    return issues


def adapt(query, historical):
    answer = transfer(query, historical)
    spec = extract_spec(query)
    if spec.pipe_type in OIL_COUNTRY_TYPES:
        if spec.steel_grade in tuple("ДЕКМЛР"):
            answer = LETTER.sub(lambda m: m["size"] + spec.steel_grade, answer, count=1)
        original = SIZE_TEXT.search(historical)
        if original and "," in original.group():
            answer = SIZE_TEXT.sub(lambda m: m.group().replace(".", ","), answer, count=1)
    return answer


def size_key(spec):
    return family(spec.pipe_type), spec.diameter, spec.wall_thickness, spec.steel_grade


def numeric_style(text):
    size = SIZE_TEXT.search(text)
    if size and ("," in size[0] or "." in size[0]):
        return "," if "," in size[0] else "."
    return None


def final_review(query, proposal):
    """Additional warnings after ranking, without changing proposed text."""
    answer = query_key(proposal.text)
    def require(message):
        if message not in proposal.reasons:
            proposal.reasons.append(message)
    for word in ("бесшовн", "электросвар"):
        if word in query and word not in answer:
            require("Согласовать тип трубы с заказчиком")
    for pattern in (r"\b(?:09г2с|13хфа|[0-9]{2}[а-я]{1,2}\d[а-я]+)(?:-\d+)*\b",
                    r"\bк\d{2}\b", r"\bсталь\s*\d{2}\b"):
        if set(re.findall(pattern, query)) - set(re.findall(pattern, answer)):
            require("Проверить марку стали и класс прочности")
    if "покрыт" in query or "покрыт" in answer:
        for term in ("без покрыт", "внутренн", "наружн", "двухслойн", "трехслойн",
                     "усиленн", "эпоксид", "полиэтилен", "изоляц"):
            if (term in query) != (term in answer):
                require("Сверить исполнение покрытия")
        if ("покрыт" in query) != ("покрыт" in answer):
            require("Сверить наличие покрытия")


class Supplier:
    def __init__(self, train):
        self.rows = {g["query"]: g for g in train}
        self.index = TfidfSearcher(self.rows)
        self.known = {code for g in train for text in g["targets"] for code in standards(text)}

        self.size_history = defaultdict(set)
        self.styles = defaultdict(set)
        for group in train:
            source = extract_spec(group["query"])
            for answer in group["targets"]:
                actual = extract_spec(answer)
                if actual.diameter and actual.wall_thickness:
                    self.size_history[size_key(source)].add((actual.diameter, actual.wall_thickness))
                style = numeric_style(answer)
                if style:
                    self.styles[(actual, frozenset(standards(answer)))].add(style)

    def format_size(self, text):
        # Учитываем только тот же тип, размер, класс и набор стандартов.
        if not numeric_style(text):
            return text
        key = extract_spec(text), frozenset(standards(text))
        styles = self.styles.get(key)
        if not styles:
            return text
        # При смешанной записи сохраняем разделитель нормализованного запроса.
        separator = "." if "." in styles else ","
        return SIZE_TEXT.sub(lambda m: m[0].replace(",", separator).replace(".", separator), text, count=1)

    def history_issues(self, wanted):
        previous = self.size_history.get(size_key(wanted), set())
        if previous - {(wanted.diameter, wanted.wall_thickness)}:
            return ["В истории для этого размера и класса менялись размеры трубы"]
        return []

    def check(self, query, text, similarity, *, history=True):
        wanted, actual = extract_spec(query), extract_spec(text)
        reasons = []
        if similarity < REVIEW_SIMILARITY:
            reasons.append("Низкое сходство с историческим запросом")
        for field, label in (("diameter", "Диаметр"), ("wall_thickness", "Стенка"),
                             ("pipe_type", "Тип трубы"), ("steel_grade", "Марка или класс")):
            value = getattr(wanted, field)
            if value is None and field == "steel_grade":
                continue
            other = getattr(actual, field)
            if value is None or other is None:
                reasons.append(label + " – требуется уточнение")
            elif value != other:
                reasons.append(f"{label} – расхождение ({value} / {other})")
        if history:
            reasons.extend(self.history_issues(wanted))
        thread = THREAD.search(query)
        if thread and thread[0].upper() not in {t.upper() for t in THREAD.findall(text)}:
            reasons.append("Не подтверждено резьбовое соединение " + thread[0].upper())
        codes = standards(text)
        if not codes or not codes <= self.known:
            reasons.append("Стандарт ответа не подтверждён историей")
        if standards(query) - codes:
            reasons.append("Стандарт запроса отличается или отсутствует в ответе")
        group = extract_pipe_group(query)
        if group and not re.search(rf"\bИ{group}\b|-{group} ТУ|группа\s*{group}\b", text, re.I):
            reasons.append("Группа трубы требует уточнения")
        reasons.extend(coating_issues(query, text.lower().replace("ё", "е")))
        return Proposal(text, round(similarity, 4), reasons)

    def recommend(self, raw):
        query = query_key(raw)
        spec = extract_spec(query)
        if spec.diameter is None or not spec.pipe_type and not re.search(r"\bтруб\w*", query):
            return [Proposal("", 0, ["Требуется уточнить тип трубы, диаметр и стенку"])]
        if "бурильн" in query and not any("бурильн" in name for name in self.rows):
            return [Proposal("", 0, ["Для бурильной трубы нужен отдельный подбор"])]
        options = {}
        scores = {}
        support = {}
        for hit in self.index.search(query, 8):
            if hit.score < MIN_SIMILARITY:
                break
            row = self.rows[hit.name]
            for answer in dict.fromkeys([row["first"], *row["targets"]]):
                if re.search(r"\bцен[аы]\b|\bруб[./ ]|с учетом доставки", answer, re.I):
                    continue
                actual_type = extract_spec(answer).pipe_type
                if spec.pipe_type and actual_type and family(spec.pipe_type) != family(actual_type):
                    continue
                text = self.format_size(adapt(query, answer))
                if text in options:
                    support[text].add(hit.name)
                    continue
                proposal = self.check(query, text, hit.score, history=False)
                if any("расхождение" in r and r.startswith(("Диаметр", "Стенка"))
                       for r in proposal.reasons):
                    continue
                support[text] = {hit.name}
                options[text] = proposal
                # Длинные примечания из соседней строки могут относиться к другому заказу.
                excess = max(0, len(text) - 2 * len(query))
                scores[text] = hit.score - excess / max(1, len(text)) - 0.1 * (answer != row["first"])


        if not options:
            return [Proposal("", 0, ["Подходящая замена не найдена"])]

        # Длинное описание покрытия переносим в первую рекомендацию, если
        # запрос совпал целиком или формулировку подтверждают другие заказы.
        neighbors = set().union(*support.values())

        def rank(proposal):
            evidence = support[proposal.text]
            confirmed = query in evidence or len(evidence) * 2 > len(neighbors) and len(evidence) > 1
            issues = len(proposal.reasons)
            priority = confirmed and not issues
            return priority, scores[proposal.text], -issues

        # Риск исторического изменения размера общий для запроса и не меняет порядок.
        ranked = sorted(options.values(), key=rank, reverse=True)[:3]
        for proposal in ranked:
            proposal.reasons.extend(self.history_issues(spec))
            final_review(query, proposal)
        return ranked
