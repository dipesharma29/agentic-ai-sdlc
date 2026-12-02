"""Checks for the Services page: the price rules and the generated page."""

import json
import sys
import unittest
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SITE))

import build  # noqa: E402
from pricing import format_inr, member_price, price_with_gst  # noqa: E402


class PricingTests(unittest.TestCase):
    def test_member_price_rounds_half_up(self):
        # 750 - 10% = 675, + 18% GST = 796.5, which the front desk charges as 797.
        self.assertEqual(member_price(750, 10, 18), 797)

    def test_member_price_examples(self):
        self.assertEqual(member_price(1200, 10, 18), 1274)
        self.assertEqual(member_price(3500, 10, 18), 3717)
        self.assertEqual(member_price(120000, 10, 18), 127440)

    def test_price_with_gst(self):
        self.assertEqual(price_with_gst(750, 18), 885)
        self.assertEqual(price_with_gst(120000, 18), 141600)

    def test_indian_digit_grouping(self):
        cases = {999: "₹999", 1000: "₹1,000", 99999: "₹99,999", 141600: "₹1,41,600",
                 1234567: "₹12,34,567"}
        for amount, expected in cases.items():
            with self.subTest(amount=amount):
                self.assertEqual(format_inr(amount), expected)


class ServicesPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data = json.loads((SITE / "data" / "services.json").read_text(encoding="utf-8"))
        cls.page = build.render(data)

    def test_active_services_are_listed(self):
        for name in ("Consultation", "Vaccination", "Dental cleaning", "Orthopaedic surgery"):
            with self.subTest(service=name):
                self.assertTrue(f"<td>{name}</td>" in self.page, f"{name} is missing from the page")

    def test_discontinued_services_are_not_listed(self):
        self.assertFalse("Grooming" in self.page, "Grooming is discontinued but still listed")

    def test_page_shows_correct_amounts(self):
        for amount in ("₹885", "₹797", "₹1,41,600", "₹1,27,440"):
            with self.subTest(amount=amount):
                self.assertTrue(f"<td>{amount}</td>" in self.page, f"{amount} is not on the page")


if __name__ == "__main__":
    unittest.main()
