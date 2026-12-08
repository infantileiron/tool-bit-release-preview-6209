import json
import os
import sys
import time
import tracemalloc
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from app import inventory, release_checks
from app.access import Actor
from app.domain.contracts import DEMOS, POLICY, RECORDS
from app.errors import Conflict
from app.service import CatalogService
from tests.support import CatalogCase, EDITOR, PUBLISHER, VIEWER, nonempty_example

BAD_FIXTURE_POLICY = {**POLICY, "aliases": {**POLICY["aliases"], "数控": "laser", "夹具": "laser"}}
NEW_WORD_POLICY = {**POLICY, "aliases": {**POLICY["aliases"], "小雕台": "router"}}
BROKEN_WORD_POLICY = {**POLICY, "aliases": {**POLICY["aliases"], "新审叫法": "no-such-term"}}


class PreviewReleaseTests(CatalogCase):
    def stage(self, policy, key="stage"):
        return self.edit("stage", {"policy": policy}, key)

    def test_single_custom_example_cannot_bypass_default_checks(self):
        generation = self.seed()
        staged = self.stage(BAD_FIXTURE_POLICY)
        query, _ = nonempty_example()
        preview = self.catalog.preview(EDITOR, {"revision": staged["revision"], "examples": [[query, None]]})
        self.assertEqual(preview["total"], len(DEMOS) + 1)
        self.assertEqual([case["origin"] for case in preview["cases"]].count("default"), len(DEMOS))
        self.assertTrue(preview["blocking"])
        with self.assertRaisesRegex(Conflict, "regresses"):
            self.edit("publish", {"revision": staged["revision"], "expected_generation": generation,
                                  "examples": [[query, None]]}, "one-sample")
        self.assertEqual(self.catalog.status()["generation"], generation)

    def test_fixture_lesson_vanishing_from_bookable_list_is_a_regression(self):
        generation = self.seed()
        staged = self.stage(BAD_FIXTURE_POLICY)
        preview = self.catalog.preview(EDITOR, {"revision": staged["revision"]})
        fixture = next(case for case in preview["cases"]
                       if case["query"].get("text", "").startswith("数控夹具"))
        self.assertEqual(fixture["before_top"], "cnc-fixture")
        self.assertEqual(fixture["after_top"], "laser-tour")
        self.assertIn("cnc-fixture", fixture["lost"])
        self.assertTrue(fixture["regression"])
        self.assertEqual(fixture["target_lost"], True)
        self.assertEqual(preview["verdict"], "regression")
        self.assertGreaterEqual(preview["regressions"], 1)
        self.assertIn("退步", preview["summary"])
        self.assertIsNotNone(fixture["note"])
        self.assertIn("退步", fixture["note"])
        with self.assertRaisesRegex(Conflict, "regresses bookable lessons"):
            self.edit("publish", {"revision": staged["revision"], "expected_generation": generation}, "regress")
        self.assertEqual(self.catalog.status()["generation"], generation)

    def test_first_item_only_change_is_visible_but_not_blocking(self):
        generation = self.seed()
        # The candidate redirects 木工→wood; the query then ranks cnc-wood first, but both
        # cnc-demo and cnc-wood remain in the bookable list. This is a first-item-only swap.
        candidate = {**POLICY, "aliases": {**POLICY["aliases"], "木工": "wood"}}
        staged = self.stage(candidate, "first-item-stage")
        query = {"text": "木工 intro age:12 date:2026-12-08"}
        preview = self.catalog.preview(EDITOR, {"revision": staged["revision"],
                                                "examples": [[query, "cnc-wood"]]})
        swapped = next(case for case in preview["cases"] if case["query"] == query)
        self.assertEqual(swapped["before_top"], "cnc-demo")
        self.assertEqual(swapped["after_top"], "cnc-wood")
        self.assertEqual(swapped["top_change_kind"], "first_item_only")
        self.assertFalse(swapped["regression"])
        self.assertEqual(swapped["lost"], [])
        self.assertIsNotNone(swapped["note"])
        self.assertTrue(swapped["pass"])
        self.assertFalse(preview["blocking"])
        self.assertGreater(preview["top_changes_only"], 0)
        self.assertEqual(preview["matched"], preview["total"])
        published = self.edit("publish", {
            "revision": staged["revision"], "expected_generation": generation,
            "expected_checksum": preview["checksum"],
            "expected_preview_checksum": preview["preview_checksum"],
            "examples": [[query, "cnc-wood"]], "require_match": True,
        }, "first-item-publish")
        self.assertGreater(published["generation"], generation)
        # The basis is spelled out so the operator sees exactly why it was not blocked.
        self.assertIn("不算退步", preview["basis"]["first_item"])
        self.assertIn("逐条写明首条变化", preview["basis"]["first_item"])

    def test_reviewed_alias_terms_are_assessed_and_visible(self):
        self.seed()
        staged = self.stage(NEW_WORD_POLICY, "good-word")
        preview = self.catalog.preview(EDITOR, {"revision": staged["revision"]})
        term = next(row for row in preview["reviewed_terms"] if row["word"] == "小雕台")
        self.assertTrue(term["pass"])
        self.assertEqual(term["target"], "router")
        self.assertEqual(term["first_bookable"], "cnc-demo")
        self.assertEqual(preview["reviewed_terms_failed"], [])
        self.assertEqual(preview["verdict"], "pass")
        # The reviewed word is enumerated explicitly, not folded silently into the count.
        self.assertIn("新审叫法 1 个", preview["summary"])

    def test_reviewed_alias_with_unknown_target_fails_before_release(self):
        generation = self.seed()
        staged = self.stage(BROKEN_WORD_POLICY, "bad-word")
        preview = self.catalog.preview(EDITOR, {"revision": staged["revision"]})
        failed = preview["reviewed_terms_failed"]
        self.assertEqual([row["word"] for row in failed], ["新审叫法"])
        self.assertEqual(preview["verdict"], "failed")
        with self.assertRaisesRegex(Conflict, "failed requested release checks"):
            self.edit("publish", {"revision": staged["revision"], "expected_generation": generation}, "bad-word-pub")
        self.assertEqual(self.catalog.status()["generation"], generation)

    def test_report_labels_catalog_and_rule_versions(self):
        generation = self.seed()
        staged = self.stage({**POLICY, "label": True}, "label")
        preview = self.catalog.preview(EDITOR, {"revision": staged["revision"]})
        self.assertEqual(preview["catalog_generation"], generation)
        self.assertEqual(preview["rules_revision"], staged["revision"])
        self.assertEqual(preview["versions"]["catalog"]["checksum"], preview["catalog_checksum"])
        self.assertEqual(preview["versions"]["rules"]["revision"], staged["revision"])
        live = self.catalog.search(VIEWER, next(iter(DEMOS))[0])
        self.assertEqual(preview["live_checksum"], live["snapshot"])

    def test_mid_evaluation_catalog_swap_reads_one_snapshot_only(self):
        self.seed()
        staged = self.stage({**POLICY, "pin": True}, "pin")
        before = self.fingerprint()
        barrier = {"fired": False}
        original = release_checks._rank

        def rank_then_ingest(*args, **kwargs):
            result = original(*args, **kwargs)
            if not barrier["fired"]:
                barrier["fired"] = True
                self.edit("ingest", {"events": [{
                    "id": "mid-flight", "sequence": 1,
                    "record": {"kind": "lesson", "title": "中途换版课", "terms":
                               ["cnc", "fixture", "wood", "router", "intro"], "ages": [9, 18],
                               "day": "2026-12-08", "minute": 500, "seats": 5, "requires": []},
                }]}, "mid-flight")
            return result

        with mock.patch.object(release_checks, "_rank", rank_then_ingest):
            preview = self.catalog.preview(EDITOR, {"revision": staged["revision"]})
        self.assertTrue(barrier["fired"])
        # A mid-flight draft swap must not leak into the evaluation or its version labels.
        for case in preview["cases"]:
            self.assertNotIn("mid-flight", case["after"])
        self.assertEqual(preview["catalog_checksum"], before["checksum"])
        self.assertEqual(preview["high_water"], before["high_water"])
        self.assertNotEqual(self.fingerprint()["high_water"], before["high_water"])

    def test_replay_does_not_add_terms_or_events(self):
        self.seed()
        staged = self.stage(NEW_WORD_POLICY, "replay-stage")
        first = self.catalog.preview(EDITOR, {"revision": staged["revision"]})
        second = self.catalog.preview(EDITOR, {"revision": staged["revision"]})
        self.assertEqual(first["reviewed_terms"], second["reviewed_terms"])
        self.assertEqual(len(first["reviewed_terms"]), 1)
        self.assertEqual(first["preview_checksum"], second["preview_checksum"])
        generation = self.catalog.status()["generation"]
        body = {"revision": staged["revision"], "expected_generation": generation}
        one = self.edit("publish", body, "replay-publish")
        two = self.edit("publish", body, "replay-publish")
        self.assertEqual(one, two)
        self.assertEqual(self.catalog.status()["generation"], one["generation"])
        self.assertEqual([event["action"] for event in self.catalog.events(PUBLISHER)].count("publish"), 1)

    def fingerprint(self):
        with self.catalog.store.transaction() as db:
            rows = inventory.rows_at_head(db)
            return {"high_water": inventory.change_number(db), "checksum": inventory.snapshot_digest(rows)}


class PreviewCapacityTests(CatalogCase):
    stage = PreviewReleaseTests.stage

    def test_twelve_hundred_aliases_preview_latency_and_memory(self):
        self.seed()
        policy = {**POLICY, "aliases": {**POLICY["aliases"],
                                        **{f"叫法{index}": "router" for index in range(1200)}}}
        staged = self.stage(policy, "capacity")
        durations = []
        tracemalloc.start()
        for index in range(20):
            start = time.perf_counter()
            preview = self.catalog.preview(EDITOR, {"revision": staged["revision"]})
            durations.append(time.perf_counter() - start)
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        durations.sort()
        p95 = durations[int(len(durations) * 0.95) - 1]
        self.assertEqual(len(preview["reviewed_terms"]), 1200)
        self.assertLess(p95, 0.500, f"p95 {p95 * 1000:.1f} ms")
        self.assertLess(peak, 256 * 1024 * 1024, f"peak {peak / 1048576:.1f} MiB")
