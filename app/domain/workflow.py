from hashlib import sha256

from .engine import lessons, vocabulary
from .intent import lexical


def _word(value):
    tokens = lexical(value)
    if len(tokens) != 1 or len(tokens[0]) > 32:
        raise ValueError("待审词须为不超过 32 字的单个检索词")
    return tokens[0]


def _queue(records, word):
    rid = "unknown-" + sha256(word.encode()).hexdigest()[:16]
    return next((r for r in records if r["id"] == rid and not r.get("withdrawn")), {
        "id": rid, "kind": "unknown", "word": word, "count": 0, "status": "open",
    })


def apply(command, payload, records, policy, context):
    if command == "change-seats":
        if set(payload) != {"lesson_id", "seats"}:
            raise ValueError("须提供 lesson_id 与 seats")
        current = next((r for r in lessons(records) if r["id"] == payload["lesson_id"]), None)
        seats = payload["seats"]
        if current is None or type(seats) is not int or not 0 <= seats <= 25:
            raise ValueError("课节不存在或余位超过 0 至 25")
        row = dict(current, seats=seats)
        return {"changes": [row], "response": row}
    if command not in {"queue-word", "approve-word"}:
        raise ValueError("未知教务动作")
    expected = {"word"} if command == "queue-word" else {"word", "target"}
    if set(payload) != expected:
        raise ValueError("词条动作缺少必要字段")
    word = _word(payload["word"])
    terms = vocabulary(records)
    if word in terms or word in policy["aliases"]:
        raise ValueError("该词已有标准意义")
    entry = _queue(records, word)
    if command == "queue-word":
        updated = dict(entry, count=entry["count"] + 1)
        return {"changes": [updated], "response": updated}
    if context.get("role") != "publisher":
        raise ValueError("只有发布员可以启用重定向")
    target = _word(payload["target"])
    if entry["count"] == 0 or entry["status"] != "open" or target not in terms:
        raise ValueError("待审词或重定向的标准词不存在")
    updated = dict(entry, status="redirected", target=target)
    revision = dict(policy, aliases={**policy["aliases"], word: target})
    return {"changes": [updated], "policy": revision, "response": updated}
