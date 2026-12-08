import re
import unicodedata
from datetime import date
from functools import lru_cache

FIELD = re.compile(r"(age|date|after):([^\s]+)")
TOKEN = re.compile(r"[a-z0-9]+(?:[-'][a-z0-9]+)*|[\u3400-\u9fff]+")
CLOCK = re.compile(r"(\d{2}):(\d{2})")
STOPS = {"the", "a", "class", "lesson", "please", "find", "show", "look"}
COURTESY = ("我想找", "我想参加", "我想看", "请问", "有没有", "想找", "查找", "课程", "课堂", "安排")


def clean(text):
    if not isinstance(text, str):
        raise ValueError("text 须为字符串")
    return unicodedata.normalize("NFKC", text).casefold().strip()


def lexical(text):
    return TOKEN.findall(clean(text))


def segment(text, aliases):
    words = _cjk_words(aliases)
    if not words:
        return lexical(text)
    chunks = _chunk_pattern(words).split(text)
    output = []
    for chunk in chunks:
        if chunk in aliases:
            output.append(chunk)
            continue
        for stop in COURTESY:
            chunk = chunk.replace(stop, " ")
        output.extend(lexical(chunk))
    return output


def _cjk_words(aliases):
    return tuple(sorted((word for word in aliases if any(ord(ch) > 127 for ch in word)),
                        key=lambda w: (-len(w), w)))


@lru_cache(maxsize=4)
def _chunk_pattern(words):
    # Compiling once per alias set keeps a large alias book inside the evaluation latency budget.
    return re.compile("(" + "|".join(re.escape(word) for word in words) + ")")


def distance(a, b, limit):
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    previous = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        current = [i]
        for j, y in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[-1] + 1, previous[j - 1] + (x != y)))
        previous = current
    return previous[-1]


def minute(value):
    match = CLOCK.fullmatch(value)
    if not match:
        raise ValueError("after 须为 HH:MM")
    hour, minutes = map(int, match.groups())
    if hour > 23 or minutes > 59:
        raise ValueError("after 超过当日钟表范围")
    return hour * 60 + minutes


def parse(query, policy, vocabulary):
    if set(query) - {"text", "completed", "limit"}:
        raise ValueError("可用搜索字段为 text、completed、limit")
    text = clean(query.get("text", ""))
    if not text or len(text) > 160:
        raise ValueError("搜索文本长度须为 1 至 160 字")
    attributes = {}
    for key, value in FIELD.findall(text):
        if key in attributes:
            raise ValueError("一项搜索属性只可指定一次")
        if key == "age":
            if not value.isascii() or not value.isdecimal() or not 6 <= int(value) <= 19:
                raise ValueError("年龄须为 6 至 19 岁整数")
            attributes[key] = int(value)
        elif key == "after":
            attributes[key] = minute(value)
        else:
            parsed = date.fromisoformat(value)
            if parsed.isoformat() != value:
                raise ValueError("日期须为 YYYY-MM-DD")
            attributes[key] = value
    completed = query.get("completed", [])
    if not isinstance(completed, list) or not all(isinstance(c, str) and c for c in completed):
        raise ValueError("completed 须为课程词数组")
    limit = query.get("limit", 8)
    if type(limit) is not int or not 1 <= limit <= 20:
        raise ValueError("limit 须为 1 至 20 整数")
    edits = policy.get("maximum_edits", 1)
    aliases = policy["aliases"]
    if type(edits) is not int or not 0 <= edits <= 2:
        raise ValueError("maximum_edits 须为 0 至 2")
    weights, unknown, evidence = {}, [], []
    for token in dict.fromkeys(segment(FIELD.sub(" ", text), aliases)):
        if token in vocabulary:
            match, weight = token, 5
        elif token in aliases and aliases[token] in vocabulary:
            match, weight = aliases[token], 4
        elif token in STOPS:
            continue
        else:
            nearest = sorted((distance(token, term, edits), term) for term in vocabulary if len(term) >= 3)
            if len(token) < 3 or not nearest or nearest[0][0] > edits or (
                len(nearest) > 1 and nearest[0][0] == nearest[1][0]
            ):
                unknown.append(token)
                continue
            match, weight = nearest[0][1], 2
        weights[match] = max(weight, weights.get(match, 0))
        evidence.append({"input": token, "intent": match, "method": {5: "exact", 4: "redirect", 2: "typo"}[weight]})
    return attributes, set(completed), limit, weights, unknown, evidence
