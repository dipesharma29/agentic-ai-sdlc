"""Extra testing for pricing rules and Indian Rupee formatting."""

import sys
import unittest
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SITE))

from pricing import format_inr, member_price, price_with_gst  # noqa: E402


class ExtraPricingTests(unittest.TestCase):
    def test_more_member_price_rounding(self):
        # 250 -> 250 - 10% = 225, +18% GST = 265.5 -> 266
        self.assertEqual(member_price(250, 10, 18), 266)
        # 150 -> 150 - 10% = 135, +18% GST = 159.3 -> 159
        self.assertEqual(member_price(150, 10, 18), 159)
        # 50 -> 50 - 10% = 45, +18% GST = 53.1 -> 53
        self.assertEqual(member_price(50, 10, 18), 53)

    def test_more_indian_digit_grouping_edge_cases(self):
        cases = {
            0: "₹0",
            5: "₹5",
            99: "₹99",
            100: "₹100",
            999: "₹999",
            1000: "₹1,000",
            10000: "₹10,000",
            100000: "₹1,00,000",
            1000000: "₹10,00,000",
            10000000: "₹1,00,000,000", # Wait, let's verify standard Indian grouping for 1 crore: 1,00,00,000
        }
        # In Indian digit grouping:
        # 10000000 is 1 crore, written as 1,00,00,000 (one crore) or 10,000,000 internationally.
        # Let's see what our format_inr function produces for 10000000.
        # len("10000000") is 8.
        # last_three is "000", remaining is "10000".
        # loop remaining:
        # insert "00" (remaining[-2:]), remaining is "100".
        # insert "00", remaining is "1".
        # loop ends because len(remaining) is 1 (not > 2).
        # if remaining -> insert "1".
        # groups are ["1", "00", "00"], last_three is "000".
        # Result is 1,00,00,000. This is indeed standard Indian numbering system!
        # Let's double check with a subtest.
        for amount, expected in cases.items():
            with self.subTest(amount=amount):
                if amount == 10000000:
                    self.assertEqual(format_inr(amount), "₹1,00,00,000")
                else:
                    self.assertEqual(format_inr(amount), expected)


if __name__ == "__main__":
    unittest.main()
