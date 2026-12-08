from .intent import parse


def lessons(records):
    return [r for r in records if r.get("kind") == "lesson" and not r.get("withdrawn")]


def vocabulary(records):
    return {term for row in lessons(records) for term in row["terms"]}


def gate(row, attributes, completed):
    age = attributes.get("age")
    if age is None:
        return "age_required"
    if not row["ages"][0] <= age <= row["ages"][1]:
        return "age"
    if "date" in attributes and row["day"] != attributes["date"]:
        return "date"
    if "after" in attributes and row["minute"] < attributes["after"]:
        return "time"
    if not set(row["requires"]) <= completed:
        return "prerequisite"
    if row["seats"] <= 0:
        return "full"
    return None


def evaluate(query, records, policy, context, limit=None):
    attributes, completed, parsed_limit, weights, unknown, evidence = parse(query, policy, vocabulary(records))
    blocked, items = {}, []
    for row in lessons(records):
        matched = sorted(set(row["terms"]) & weights.keys())
        if not matched:
            continue
        reason = gate(row, attributes, completed)
        if reason:
            blocked[reason] = blocked.get(reason, 0) + 1
            continue
        items.append({
            "id": row["id"], "title": row["title"], "score": sum(weights[m] for m in matched),
            "matched_intents": matched, "day": row["day"], "minute": row["minute"], "seats": row["seats"],
        })
    items.sort(key=lambda r: (-r["score"], r["day"], r["minute"], r["id"]))
    shown = parsed_limit if limit is None else limit
    return {"items": items[:shown], "metadata": {
        "attributes": attributes, "intent_evidence": evidence, "unrecognized": unknown, "excluded": blocked,
    }}
