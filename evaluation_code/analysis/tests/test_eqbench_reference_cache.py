"""Exercise reuse of normal EQBench reference literals, entirely offline."""

import ast
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch


SCORER_PATH = (
    Path(__file__).resolve().parents[2]
    / "src/custom_tasks/benchmark-compact/ko-eqbench/utils.py"
)
FIELD = "reference_answer_fullscale"
LABELS = ("calm", "hope", "sad", "surprise")


def fixture(index):
    reference = {f"emotion{i}": label for i, label in enumerate(LABELS, 1)}
    ratings = [(index // 11**i) % 11 for i in range(4)]
    reference.update({f"emotion{i}_score": rating for i, rating in enumerate(ratings, 1)})
    return {FIELD: repr(reference)}, [
        "\n".join(f"{label}: {rating}" for label, rating in zip(LABELS, ratings))
    ]


class EQBenchReferenceCacheTests(unittest.TestCase):
    def setUp(self):
        self.score = runpy.run_path(str(SCORER_PATH))["calculate_score_fullscale"]

    def test_repeated_reference_reuses_parse_without_reusing_score(self):
        doc, response = fixture(71)
        original_doc = doc.copy()
        original_response = response.copy()
        with patch.object(ast, "literal_eval", wraps=ast.literal_eval) as parse:
            result = self.score(doc, response)
            self.assertEqual(result, {"eqbench": 100.0, "percent_parseable": 100})
            self.assertEqual(
                self.score(doc, ["\n".join(response[0].splitlines()[:-1])]),
                {"eqbench": 0, "percent_parseable": 0},
            )
            newer = self.score(doc, response)
            self.assertIsNot(result, newer)
            self.assertEqual(result, newer)
            self.assertEqual(parse.call_count, 1)
        self.assertEqual(doc, original_doc)
        self.assertEqual(response, original_response)

    def test_distinct_references_have_bounded_reuse(self):
        with patch.object(ast, "literal_eval", wraps=ast.literal_eval) as parse:
            for index in range(300):
                self.assertEqual(self.score(*fixture(index))["eqbench"], 100.0)
            self.assertEqual(parse.call_count, 300)
            self.assertEqual(self.score(*fixture(299))["eqbench"], 100.0)
            self.assertEqual(parse.call_count, 300)
            self.assertEqual(self.score(*fixture(0))["eqbench"], 100.0)
            self.assertEqual(parse.call_count, 301)
        self.assertEqual(self.score.__globals__["_parse_reference"].cache_info().currsize, 256)

    def test_non_string_reference_retains_native_literal_eval_path(self):
        doc, response = fixture(20)
        node = ast.parse(doc[FIELD], mode="eval")
        with patch.object(ast, "literal_eval", wraps=ast.literal_eval) as parse:
            for _ in range(2):
                self.assertEqual(self.score({FIELD: node}, response)["eqbench"], 100.0)
            self.assertEqual(parse.call_count, 2)


if __name__ == "__main__":
    unittest.main()
