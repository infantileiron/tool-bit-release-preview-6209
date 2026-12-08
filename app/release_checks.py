import re

from app import inventory, policies, releases
from app.domain.contracts import DEMOS
from app.domain.engine import lessons
from app.errors import BusinessError, Conflict
from app.jsoncodec import digest, integer, object_value
from app.search import context_for, execute


CHECKSUM = re.compile(r"[0-9a-f]{64}")

# Ask the engine for the widest list it supports, then judge "disappeared from the bookable
# list" against the list the student sees (display window, default 8, never narrowed below 8).
LIST_LIMIT = 20

# This basis is emitted with every preview: it states what counts as a regression and why a
# first-item-only swap is surfaced but not blocked.
BASIS = {
    "regression": "目标课（即样例写明的预期课）从候选可约列表（引擎支持的完整排序，最多 20 条）消失，"
                  "即记为退步；有退步不上线，旧版保持在线。预期为空的样例只要求无课，不设退步目标。",
    "first_item": "目标课仍在可约列表、只是首条换位时，不算退步、不拦截；"
                  "但按首条习惯点课的学员可能改选，所以逐条写明首条变化供人复核。",
    "failure": "默认业务样例（含“数控夹具”）始终运行，业务样例首条与目标不符即失败；失败不上线，保留旧版。",
    "reviewed_terms": "规则修订相对旧版新增或改指向的待审叫法逐条纳入评估并写明首条落点；目标词必须存在于候选课册，否则按失败处理。",
    "versions": "整次评估固定读取同一份课册快照和同一规则修订；报告标注课册 generation/checksum 与规则 revision。",
}


def _snapshot(db):
    snapshot = inventory.rows_at_head(db)
    return [row[2] for row in snapshot], inventory.change_number(db), inventory.snapshot_digest(snapshot)


def _version(generation, revision, checksum):
    return {"generation": generation, "revision": revision, "checksum": checksum}


def _live(db):
    # One read pins the whole evaluation to a single published generation and rule revision.
    current = releases.active(db)
    if current is None:
        return None, [], None, _version(0, 0, None)
    rows = [body for _, _, body in releases.checked_snapshot(db, current)]
    return current, rows, policies.get(db, current["revision"]), _version(
        current["generation"], current["revision"], current["checksum"])


DEFAULT_WINDOW = 8


def _visible(query):
    # Display window only; bookability itself is judged against the full ranked list.
    limit = query.get("limit", DEFAULT_WINDOW)
    return max(DEFAULT_WINDOW, min(limit, LIST_LIMIT)) if type(limit) is int else DEFAULT_WINDOW


def _rank(query, rows, policy, actor, version, generation):
    # Rank over the full supported list so "still bookable" is judged on the whole list, not
    # on a caller-chosen limit; the query itself is still parsed (and validated) verbatim.
    context = context_for(actor, {"revision": version["revision"], "generation": generation}, query)
    result = execute(query, rows, policy, context, limit=LIST_LIMIT)
    return [item["id"] for item in result["items"]]


def _cases(cases):
    if not isinstance(cases, (list, tuple)) or not 1 <= len(cases) <= 100:
        raise BusinessError("Supply 1–100 query examples")
    output = []
    for case in cases:
        if not isinstance(case, (list, tuple)) or len(case) != 2:
            raise BusinessError("Each example is [query, expected_top_id]")
        query, expected = case
        query = object_value(query, "example query")
        if expected is not None and not isinstance(expected, str):
            raise BusinessError("Expected item ID must be a string or null")
        output.append((query, expected))
    return output


def _trace(query, expected, before_items, after_items, live, origin):
    # "Disappeared from the bookable list" is judged over the full supported ranking: a lesson
    # that drops out of the engine's list is gone even if it used to sit below the display window.
    # The regression target is the expected lesson; when no id is pinned, the previous top lesson.
    before_top = before_items[0] if before_items else None
    after_top = after_items[0] if after_items else None
    top_changed = before_top != after_top if live else False
    lost = [item for item in before_items if item not in after_items]
    gained = [item for item in after_items if item not in before_items]
    # The regression target is the pinned expected lesson. A negative sample ("no lesson") pins
    # no target, so its list can only shrink as an improvement, never as a regression.
    target = expected if isinstance(expected, str) else None
    target_lost = bool(live and isinstance(target, str)
                       and target in before_items and target not in after_items)
    if not live:
        kind = "initial"
    elif not top_changed:
        kind = "unchanged"
    elif target_lost:
        kind = "target_lost"
    else:
        kind = "first_item_only"
    window = _visible(query)
    return {
        "origin": origin,
        "query": query,
        "expected": expected,
        "target": target,
        "visible_limit": window,
        "before_top": before_top,
        "after_top": after_top,
        "before": before_items[:window],
        "after": after_items[:window],
        "before_list": before_items,
        "after_list": after_items,
        "pass": after_top == expected,
        "top_change": top_changed,
        "top_change_kind": kind,
        "lost": lost,
        "gained": gained,
        "target_lost": target_lost,
        "regression": target_lost,
    }


def _change_note(trace):
    if not trace["top_change"]:
        return None
    before = trace["before_top"] or "（无）"
    after = trace["after_top"] or "（无）"
    if trace["regression"]:
        return f"首条 {before} → {after}；可约列表少了 {', '.join(trace['lost'])}，按退步处理，不上线。"
    return (f"首条 {before} → {after}；两门仍可约，记为换首条、不拦截，请按首条习惯复核。")


def _alias_words(policy):
    aliases = policy.get("aliases", {}) if isinstance(policy, dict) else {}
    return {word: target for word, target in aliases.items()
            if isinstance(word, str) and isinstance(target, str)}


def _reviewed_terms(candidate_rows, live_policy, candidate_policy):
    live_words = _alias_words(live_policy) if isinstance(live_policy, dict) else {}
    by_term = {}
    for row in lessons(candidate_rows):
        for term in row.get("terms", ()):
            by_term.setdefault(term, []).append(row)
    # Sort each term's lesson list once, not once per (possibly 1,200) reviewed word.
    order = lambda row: (row["day"], row["minute"], row["id"])
    by_term = {term: sorted(rows_at_term, key=order) for term, rows_at_term in by_term.items()}
    terms = set(by_term)
    report = []
    for word, target in sorted(_alias_words(candidate_policy).items()):
        if word in live_words and live_words[word] == target:
            continue
        # New or retargeted reviewed words must redirect to a term some candidate lesson carries.
        # Listing is capped so a 1,200-word review stays bounded in output and memory.
        first = by_term.get(target, ())
        report.append({
            "word": word,
            "target": target,
            "kind": "retargeted" if word in live_words else "new",
            "target_known": target in terms,
            "target_lessons": [row["id"] for row in first[:5]],
            "target_lesson_count": len(first),
            "first_bookable": first[0]["id"] if first else None,
            "pass": target in terms and bool(first),
        })
    return report


def assess(db, actor, revision, examples=None, snapshot=None):
    snapshot = snapshot or _snapshot(db)
    rows, high_water, checksum = snapshot
    if checksum is None:
        checksum = inventory.snapshot_digest([(f"_r{index}", 0, body) for index, body in enumerate(rows)])
    policy = policies.get(db, revision)
    current, live_rows, live_policy, live_version = _live(db)
    generation = current["generation"] if current else 0
    candidate_version = _version(generation, revision, checksum)
    requested = _cases(examples) if examples is not None else []
    cases = [(query, expected, "default") for query, expected in _cases(list(DEMOS))]
    cases += [(query, expected, "requested") for query, expected in requested]
    traces = []
    for query, expected, origin in cases:
        before = _rank(query, live_rows, live_policy, actor, live_version, live_version["generation"]) \
            if live_policy is not None else []
        after = _rank(query, rows, policy, actor, candidate_version, generation)
        case = _trace(query, expected, before, after, live_policy is not None, origin)
        case["note"] = _change_note(case)
        traces.append(case)
    reviewed = _reviewed_terms(rows, live_policy, policy)
    reviewed_failed = [term for term in reviewed if not term["pass"]]
    matched = sum(trace["pass"] for trace in traces)
    failed = [trace for trace in traces if not trace["pass"]]
    regressed = [trace for trace in traces if trace["regression"]]
    top_changed = [trace for trace in traces if trace["top_change"]]
    first_only = [trace for trace in top_changed if not trace["regression"]]
    blocking = bool(failed or regressed or reviewed_failed)
    if regressed:
        verdict = "regression"
    elif failed or reviewed_failed:
        verdict = "failed"
    elif top_changed:
        verdict = "first_item_changed"
    else:
        verdict = "pass"
    signature = digest({
        "policy": policy,
        "revision": revision,
        "generation": generation,
        "high_water": high_water,
        "checksum": checksum,
        "live": live_version,
        "examples": [(query, expected, origin) for query, expected, origin in cases],
        "checks": [{key: trace[key] for key in ("origin", "query", "expected", "visible_limit", "before",
                                               "after", "pass", "top_change", "lost", "gained", "regression")}
                   for trace in traces],
        "reviewed": reviewed,
    })
    return {
        "matched": matched,
        "total": len(traces),
        "cases": traces,
        "failures": failed,
        "regressions": len(regressed),
        "regressed_cases": regressed,
        "top_changes": len(top_changed),
        "top_changes_only": len(first_only),
        "reviewed_terms": reviewed,
        "reviewed_terms_failed": reviewed_failed,
        "blocking": blocking,
        "verdict": verdict,
        "summary": (f"合计 {len(traces)} 条，通过 {matched} 条；退步 {len(regressed)} 条，"
                    f"首条变化 {len(top_changed)} 条（仅换首条 {len(first_only)} 条），"
                    f"失败 {len(failed)} 条，新审叫法 {len(reviewed)} 个。"),
        "generation": generation,
        "revision": revision,
        "high_water": high_water,
        "checksum": checksum,
        "catalog_generation": generation,
        "catalog_checksum": checksum,
        "rules_revision": revision,
        "live_generation": live_version["generation"],
        "live_revision": live_version["revision"],
        "live_checksum": live_version["checksum"],
        "versions": {"catalog": candidate_version, "rules": {"revision": revision}, "live": live_version},
        "basis": BASIS,
        "preview_checksum": signature,
    }


def preview(db, actor, payload):
    payload = object_value(payload)
    current = releases.active(db) or {"generation": 0, "revision": 0}
    revision = payload.get("revision", current["revision"])
    return assess(db, actor, revision, payload.get("examples"))


def _expect(body, field, actual):
    if field not in body:
        return
    expected = body[field]
    if field == "expected_high_water":
        expected = integer(expected, field)
    elif not isinstance(expected, str) or not CHECKSUM.fullmatch(expected):
        raise BusinessError(f"{field} must be a lowercase SHA-256 digest")
    if actual != expected:
        raise Conflict("Draft changed after preview", details={field.removeprefix("expected_"): actual})


def publish(db, actor, body):
    current = releases.require_generation(db, body.get("expected_generation")) or {"generation": 0}
    revision = integer(body.get("revision"), "revision", 1)
    require_match = body.get("require_match", False)
    if type(require_match) is not bool:
        raise BusinessError("require_match must be boolean")
    snapshot = _snapshot(db)
    _, high_water, checksum = snapshot
    _expect(body, "expected_high_water", high_water)
    _expect(body, "expected_checksum", checksum)
    policies.get(db, revision)
    # Always run the default business cases plus any explicit ones. A custom example can only
    # add checks, so one lucky sample can never promote a candidate the book would reject.
    report = assess(db, actor, revision, body.get("examples"), snapshot)
    _expect(body, "expected_preview_checksum", report["preview_checksum"])
    if report["regressions"]:
        raise Conflict("Candidate regresses bookable lessons", details={
            "matched": report["matched"], "total": report["total"],
            "regressions": report["regressions"], "failures": report["failures"],
            "regressed_cases": report["regressed_cases"],
        })
    if report["failures"] or report["reviewed_terms_failed"] or (
            require_match and report["matched"] != report["total"]):
        raise Conflict("Draft failed requested release checks", details={
            "matched": report["matched"], "total": report["total"],
            "failures": report["failures"], "reviewed_terms_failed": report["reviewed_terms_failed"],
        })
    return releases.publish(db, revision, body["expected_generation"], actor.name)
