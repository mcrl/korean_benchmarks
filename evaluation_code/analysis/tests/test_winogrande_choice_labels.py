"""Offline regression checks for the released Ko-WinoGrande adapters."""

from pathlib import Path
import runpy
import unittest


ADAPTERS = (
    Path(__file__).resolve().parents[2]
    / "src/custom_tasks/benchmark-compact/winogrande"
)
MC = runpy.run_path(str(ADAPTERS / "preprocess_winogrande.py"))
GEN = runpy.run_path(str(ADAPTERS / "preprocess_winogrande_gen.py"))


class WinoGrandeChoiceLabels(unittest.TestCase):
    def check_alignment(self, doc):
        before, _, after = doc["sentence"].partition("_")
        options = (doc["option1"], doc["option2"])
        gold = int(doc["answer"]) - 1

        with self.subTest(adapter="multiple-choice"):
            self.assertEqual(MC["doc_to_text"](doc), before.rstrip())
            choices = MC["doc_to_choice"](doc)
            self.assertEqual(choices, [option + after for option in options])
            index = MC["doc_to_target"](doc)
            self.assertEqual(index, gold)
            self.assertEqual(choices[index], options[gold] + after)

        with self.subTest(adapter="generative"):
            lines = GEN["doc_to_text"](doc).splitlines()
            generated_choices = [
                line for line in lines if line.startswith(("A. ", "B. "))
            ]
            self.assertEqual(
                generated_choices, [f"A. {options[0]}", f"B. {options[1]}"]
            )
            label = GEN["doc_to_target"](doc)
            self.assertEqual(label, "AB"[gold])
            self.assertEqual(generated_choices["AB".index(label)][3:], options[gold])

    def test_choices_and_gold_match_the_one_based_record(self):
        for sentence in ("친구는 _에게 책을 건넸다.", "선생님이 _ 옆에 섰다."):
            for answer in (1, 2, "1", "2"):
                doc = {
                    "sentence": sentence,
                    "option1": "민수",
                    "option2": "서연",
                    "answer": answer,
                }
                with self.subTest(sentence=sentence, answer=answer):
                    self.check_alignment(doc)

    def test_swapping_choices_and_gold_preserves_selected_completion(self):
        for answer in (1, 2, "1", "2"):
            doc = {
                "sentence": "기자는 _에게 길을 물었다.",
                "option1": "지수",
                "option2": "현우",
                "answer": answer,
            }
            swapped = {
                **doc,
                "option1": doc["option2"],
                "option2": doc["option1"],
                "answer": type(answer)(3 - int(answer)),
            }
            with self.subTest(answer=answer):
                self.check_alignment(doc)
                self.check_alignment(swapped)

                idx, swapped_idx = (
                    MC["doc_to_target"](record) for record in (doc, swapped)
                )
                self.assertEqual(swapped_idx, 1 - idx)
                self.assertEqual(
                    MC["doc_to_choice"](doc)[idx],
                    MC["doc_to_choice"](swapped)[swapped_idx],
                )

                label, swapped_label = (
                    GEN["doc_to_target"](record) for record in (doc, swapped)
                )
                self.assertEqual(swapped_label, {"A": "B", "B": "A"}[label])


if __name__ == "__main__":
    unittest.main()
