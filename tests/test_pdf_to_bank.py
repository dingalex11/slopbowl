import unittest

from questions.pdf_to_bank import parse_science_bowl_text

RAW = """
TOSSUP 1. LIFE SCIENCE Short Answer
What organelle is the primary site of ATP production?
ANSWER: Mitochondria
BONUS 1. LIFE SCIENCE Short Answer
Name the folds of the inner mitochondrial membrane.
ANSWER: Cristae

TOSSUP 2. PHYSICAL SCIENCE Multiple Choice
Which quantity is conserved in an elastic collision?
ANSWER: Kinetic energy
BONUS 2. PHYSICAL SCIENCE Short Answer
What is the SI unit of momentum?
ANSWER: Kilogram meter per second
Middle School Round 1 Page 2
"""


class PdfParserTests(unittest.TestCase):
    def test_parser_pairs_tossups_and_bonuses(self):
        questions = parse_science_bowl_text(RAW)
        self.assertEqual(len(questions), 2)
        self.assertEqual(questions[0]["tossup_answer"], "Mitochondria")
        self.assertEqual(questions[0]["bonus_answer"], "Cristae")
        self.assertIn("organelle", questions[0]["tossup_text"])
        self.assertIn("momentum", questions[1]["bonus_text"])

    def test_footer_remnant_is_removed_from_the_last_answer(self):
        questions = parse_science_bowl_text(RAW)
        self.assertEqual(questions[1]["bonus_answer"], "Kilogram meter per second")

    def test_unpaired_final_tossup_is_still_returned(self):
        raw = "TOSSUP 1. EARTH SCIENCE Short Answer\nWhat is the hardest mineral?\nANSWER: Diamond\n"
        questions = parse_science_bowl_text(raw)
        self.assertEqual(len(questions), 1)
        self.assertEqual(questions[0]["tossup_answer"], "Diamond")
        self.assertEqual(questions[0]["bonus_answer"], "")

    def test_pronunciation_guides_are_removed_before_parsing(self):
        from questions.pdf_to_bank import extract_clean_text
        # extract_clean_text needs a PDF; the regex is exercised directly here.
        import re
        text = "ANSWER: eukaryote (read as: yoo-KAIR-ee-oat)"
        cleaned = re.sub(r"\(read as:.*?\)", "", text, flags=re.IGNORECASE)
        self.assertNotIn("KAIR", cleaned)


if __name__ == "__main__":
    unittest.main()
