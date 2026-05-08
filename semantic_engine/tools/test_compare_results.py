import unittest

from compare_results import compare, _normalize


class TestNormalize(unittest.TestCase):
    def test_none(self):
        self.assertIsNone(_normalize(None))

    def test_iso_date_passthrough(self):
        self.assertEqual(_normalize("2024-01-31"), "2024-01-31")

    def test_timestamp_at_midnight_collapses_to_date(self):
        self.assertEqual(_normalize("2024-01-31 00:00:00"), "2024-01-31")
        self.assertEqual(_normalize("2024-01-31T00:00:00"), "2024-01-31")
        self.assertEqual(_normalize("2024-01-31 00:00:00.000"), "2024-01-31")
        self.assertEqual(_normalize("2024-01-31 00:00:00+00:00"), "2024-01-31")

    def test_timestamp_t_vs_space_normalized(self):
        self.assertEqual(_normalize("2024-01-31T12:34:56"), _normalize("2024-01-31 12:34:56"))

    def test_trailing_zero_microseconds_stripped(self):
        self.assertEqual(_normalize("2024-01-31 12:00:00.000"), _normalize("2024-01-31 12:00:00"))
        self.assertEqual(
            _normalize("2024-01-31 12:00:00.120"), _normalize("2024-01-31 12:00:00.12")
        )

    def test_decimal_trailing_zeros(self):
        self.assertEqual(_normalize("1.50"), _normalize("1.5"))
        self.assertEqual(_normalize(1.5), _normalize("1.50"))
        self.assertEqual(_normalize("100"), _normalize(100))


class TestCompare(unittest.TestCase):
    def test_date_vs_timestamp_at_midnight_matches(self):
        result = compare(
            {"a": "2024-01-31"},
            {"a": "2024-01-31 00:00:00"},
        )
        self.assertEqual(result["match_count"], 1)
        self.assertEqual(result["counter_examples"], [])

    def test_trailing_zero_decimal_matches(self):
        result = compare({"a": "1.50"}, {"a": 1.5})
        self.assertEqual(result["match_count"], 1)

    def test_real_diff_still_flagged(self):
        result = compare({"a": "2024-02-29"}, {"a": "2024-02-28"})
        self.assertEqual(result["match_count"], 0)
        self.assertEqual(len(result["counter_examples"]), 1)

    def test_null_both_sides_matches(self):
        result = compare({"a": None}, {"a": None})
        self.assertEqual(result["match_count"], 1)

    def test_null_one_side_diverges(self):
        result = compare({"a": None}, {"a": "2024-01-01"})
        self.assertEqual(result["match_count"], 0)


if __name__ == "__main__":
    unittest.main()
