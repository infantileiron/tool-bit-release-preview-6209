"""Capacity probe: 1,200 reviewed aliases, per-evaluation latency and peak memory."""
import json
import os
import random
import resource
import sys
import time
import tracemalloc

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.domain.engine import evaluate

ALIASES = 1200
LESSONS = 1200


def catalog():
    records = []
    for i in range(LESSONS):
        records.append({
            "id": f"lesson-{i:04d}", "kind": "lesson", "title": f"课节{i}",
            "terms": ["cnc", f"t{i}", "intro"], "ages": [9, 18],
            "day": "2026-12-08", "minute": 600, "seats": 5, "requires": [],
        })
    policy = {"aliases": {}, "maximum_edits": 1}
    for i in range(ALIASES):
        policy["aliases"][f"叫法{i}"] = "cnc"
    return records, policy


def main():
    records, policy = catalog()
    queries = []
    for i in range(300):
        kind = i % 3
        if kind == 0:
            queries.append({"text": f"请问有没有叫法{i % ALIASES}课程 age:12"})
        elif kind == 1:
            queries.append({"text": f"cncc age:12 date:2026-12-08 limit:{1 + i % 20}"})
        else:
            queries.append({"text": f"叫法{i % ALIASES} age:12"})
    tracemalloc.start()
    samples = []
    for query in queries:
        start = time.perf_counter()
        evaluate(query, records, policy, {})
        samples.append(time.perf_counter() - start)
    current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    samples.sort()
    p95 = samples[int(len(samples) * 0.95) - 1]
    print(json.dumps({
        "aliases": ALIASES, "lessons": LESSONS, "evaluations": len(samples),
        "p50_ms": round(samples[len(samples) // 2] * 1000, 2),
        "p95_ms": round(p95 * 1000, 2),
        "max_ms": round(samples[-1] * 1000, 2),
        "peak_mb": round(peak / 1_048_576, 2),
        "maxrss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 2),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
