"""Terms: how records and queries are cut, and the caps that keep any record indexable."""

from __future__ import annotations

import json
import unittest

from tests.indexer import indexer_env


class Cutting(unittest.TestCase):
    def setUp(self):
        self.terms = indexer_env.load("indexer", "terms")

    def tearDown(self):
        indexer_env.unload("indexer")

    def test_runs_of_letters_and_digits_folded(self):
        self.assertEqual(self.terms.cut("Café_Final-v2.MOV"), ["cafe", "final", "v2", "mov"])
        self.assertEqual(self.terms.cut("STRASSE Straße"), ["strasse", "strasse"])

    def test_letters_without_a_separate_accent_are_spelled_plainly(self):
        self.assertEqual(self.terms.cut("Nørrebro Æble Łódź"), ["norrebro", "aeble", "lodz"])

    def test_scripts_other_than_latin_are_kept(self):
        self.assertEqual(self.terms.cut("東京 タワー"), ["東京", "タワー"])

    def test_short_runs_stopwords_and_blobs_are_left_out(self):
        blob = "a" * (self.terms.MAX_TERM + 1)
        self.assertEqual(self.terms.cut(f"a day at the harbour {blob} x 42"), ["day", "harbour", "42"])

    def test_only_the_scanned_window_of_a_value_is_read(self):
        text = "alpha " * 10 + "omega"
        self.assertNotIn("omega", self.terms.cut(text, limit=20))
        self.assertIn("omega", self.terms.cut(text, limit=None))

    def test_a_term_never_holds_the_index_separator(self):
        for term in self.terms.cut("tag#one #two three#"):
            self.assertNotIn("#", term)

    def test_query_terms_are_distinct_in_typed_order_and_bounded(self):
        self.assertEqual(self.terms.of_query("Harbour sunrise harbour"), ["harbour", "sunrise"])
        many = " ".join(f"word{i}" for i in range(20))
        self.assertEqual(len(self.terms.of_query(many)), 8)
        self.assertEqual(self.terms.of_query("the of a"), [])


class RecordTerms(unittest.TestCase):
    def setUp(self):
        self.terms = indexer_env.load("indexer", "terms")

    def tearDown(self):
        indexer_env.unload("indexer")

    def record(self, **fields):
        base = {"original_name": "Harbour_Sunrise.mov", "media_type": "video", "content_type": "video/quicktime",
                "metadata": {}}
        base.update(fields)
        return base

    def test_each_term_takes_the_weight_of_the_best_source_it_appears_in(self):
        found, truncated = self.terms.of_record(self.record(metadata={"location": "harbour wall", "harbour": "north"}))
        self.assertEqual(found["harbour"], self.terms.WEIGHTS["name"])
        self.assertEqual(found["wall"], self.terms.WEIGHTS["metadata_value"])
        self.assertEqual(found["location"], self.terms.WEIGHTS["metadata_key"])
        self.assertEqual(found["quicktime"], self.terms.WEIGHTS["type"])
        self.assertFalse(truncated)

    def test_metadata_is_read_in_key_order(self):
        found, _ = self.terms.of_record(self.record(original_name="", metadata={"b": "second", "a": "first"}))
        self.assertLess(list(found).index("first"), list(found).index("second"))

    def test_an_asset_is_indexed_under_at_most_max_terms(self):
        words = " ".join(f"word{i}" for i in range(5000))
        found, truncated = self.terms.of_record(self.record(metadata={"notes": words}))
        self.assertEqual(len(found), self.terms.MAX_TERMS)
        self.assertTrue(truncated)
        self.assertIn("harbour", found, "the name comes first and is never crowded out")

    def test_three_hundred_kilobytes_of_metadata_are_cut_within_the_caps(self):
        value = " ".join(f"scene{i} take{i % 97}" for i in range(20000))
        metadata = {f"field{n:02d}": value[n * 4000:(n + 1) * 4000 + 300000 // 80] for n in range(80)}
        metadata["shot_list"] = value
        self.assertGreater(len(json.dumps(metadata)), 300 * 1024)
        found, truncated = self.terms.of_record(self.record(metadata=metadata))
        self.assertTrue(truncated)
        self.assertLessEqual(len(found), self.terms.MAX_TERMS)
        self.assertTrue(all(len(t) <= self.terms.MAX_TERM for t in found))

    def test_more_metadata_entries_than_are_read_marks_the_asset_truncated(self):
        metadata = {f"k{i:03d}": "v" for i in range(self.terms.MAX_FIELDS + 1)}
        _, truncated = self.terms.of_record(self.record(metadata=metadata))
        self.assertTrue(truncated)

    def test_values_that_are_not_text_are_skipped(self):
        found, _ = self.terms.of_record(self.record(original_name=None, metadata={"n": 5, "ok": "yes"}))
        self.assertIn("yes", found)
        self.assertNotIn("5", found)


if __name__ == "__main__":
    unittest.main()
