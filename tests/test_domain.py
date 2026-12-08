import unittest

from app.domain.contracts import DEMOS, OTHER_POLICY, POLICY, RECORDS
from app.domain.engine import evaluate
from app.domain.workflow import apply


class ClassroomTests(unittest.TestCase):
    def search(self, text, **kwargs):
        return evaluate({"text": text, **kwargs}, RECORDS, POLICY, {})

    def test_demos(self):
        for query, expected in DEMOS:
            result = evaluate(query, RECORDS[::-1], POLICY, {})["items"]
            self.assertEqual(result[0]["id"] if result else None, expected)

    def test_prerequisite_is_required(self):
        self.assertEqual(self.search("fixture age:15")["metadata"]["excluded"], {"prerequisite": 1})

    def test_time_gate(self):
        self.assertEqual(self.search("cnc age:12 after:10:30")["items"][0]["id"], "cnc-wood")

    def test_chinese_phrase_recognizes_embedded_subject_and_material(self):
        response = self.search("请问有没有木件数控课程 age:12")
        self.assertEqual(response["items"][0]["id"], "cnc-wood")
        self.assertEqual(response["metadata"]["unrecognized"], [])

    def test_full_lesson_does_not_surface(self):
        self.assertEqual(self.search("cnc age:10 date:2026-12-07")["metadata"]["excluded"]["full"], 1)

    def test_missing_age_yields_needs_age(self):
        self.assertEqual(self.search("cnc")["metadata"]["excluded"]["age_required"], 4)

    def test_preview_redirect(self):
        query = {"text": "小雕台 age:10"}
        self.assertEqual(evaluate(query, RECORDS, POLICY, {})["items"], [])
        self.assertEqual(evaluate(query, RECORDS, OTHER_POLICY, {})["items"][0]["id"], "cnc-demo")

    def test_unknown_word_review(self):
        queued = apply("queue-word", {"word": "新木台"}, RECORDS, POLICY, {})
        records = [*RECORDS, *queued["changes"]]
        with self.assertRaises(ValueError):
            apply("approve-word", {"word": "新木台", "target": "router"}, records, POLICY, {"role": "editor"})
        approved = apply("approve-word", {"word": "新木台", "target": "router"}, records, POLICY, {"role": "publisher"})
        self.assertEqual(approved["policy"]["aliases"]["新木台"], "router")
        self.assertNotIn("新木台", POLICY["aliases"])

    def test_seat_update_reopens(self):
        rows = [x for x in RECORDS if x["id"] != "cnc-monday"]
        rows += apply("change-seats", {"lesson_id": "cnc-monday", "seats": 2}, RECORDS, POLICY, {})["changes"]
        self.assertEqual(evaluate({"text": "cnc age:10 date:2026-12-07"}, rows, POLICY, {})["items"][0]["id"], "cnc-monday")

    def test_duplicate_attribute_rejected(self):
        with self.assertRaises(ValueError):
            self.search("cnc age:10 age:14")
