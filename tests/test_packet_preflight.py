import unittest

from core.packet_preflight import preflight_question_bank


def question(**overrides):
    data = {
        "category": "Life Science",
        "type": "Short Answer",
        "tossup_text": "What organelle produces ATP?",
        "tossup_answer": "Mitochondria",
        "bonus_text": "Name the membrane-bound folds inside it.",
        "bonus_answer": "Cristae",
    }
    data.update(overrides)
    return data


class PacketPreflightTests(unittest.TestCase):
    def test_valid_packet_reports_counts_preview_and_ok(self):
        report = preflight_question_bank([question()])
        self.assertTrue(report["ok"])
        self.assertEqual(report["questionCount"], 1)
        self.assertEqual(report["categories"], {"Life Science": 1})
        self.assertEqual(report["preview"]["tossup_answer"], "Mitochondria")
        self.assertEqual(report["errors"], [])

    def test_missing_answer_is_an_error_and_blocks_use(self):
        report = preflight_question_bank([question(tossup_answer="")])
        self.assertFalse(report["ok"])
        self.assertTrue(any("tossup answer is empty" in item.lower() for item in report["errors"]))

    def test_duplicate_question_is_a_warning_not_a_hard_failure(self):
        report = preflight_question_bank([question(), question()])
        self.assertTrue(report["ok"])
        self.assertEqual(report["duplicates"], [2])
        self.assertTrue(any("repeats question 1" in item for item in report["warnings"]))

    def test_invalid_bank_shape_returns_a_report_instead_of_raising(self):
        report = preflight_question_bank({"not": "a bank"})
        self.assertFalse(report["ok"])
        self.assertEqual(report["questionCount"], 0)
        self.assertTrue(report["errors"])

    def test_unknown_category_is_grouped_with_a_warning(self):
        report = preflight_question_bank([question(category="Underwater Basket Weaving")])
        self.assertTrue(report["ok"])
        self.assertTrue(any("not a standard drill subject" in item for item in report["warnings"]))


if __name__ == "__main__":
    unittest.main()
