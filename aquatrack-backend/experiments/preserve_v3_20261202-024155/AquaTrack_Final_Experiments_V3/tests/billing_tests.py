from django.test import TestCase
from decimal import Decimal

from billing.services import calculate_bill


class CowdBillTests(TestCase):
    """The three worked examples from the paper (business rule 6)."""

    def test_minimum_charge(self):
        self.assertEqual(float(calculate_bill(10)["total"]), 218.40)

    def test_15_cubic_meters(self):
        self.assertEqual(float(calculate_bill(15)["total"]), 371.15)

    def test_27_cubic_meters(self):
        self.assertEqual(float(calculate_bill(27)["total"]), 746.85)

    def test_top_tier(self):
        # 218.40 + 30.55*10 + 31.85*10 + 33.65*10 + 36.00*5
        self.assertEqual(float(calculate_bill(45)["total"]), 1358.90)

    def test_zero_decimal_and_every_tier_boundary(self):
        cases = {
            0: Decimal("218.40"),
            9.99: Decimal("218.40"),
            10: Decimal("218.40"),
            10.01: Decimal("218.7055").quantize(Decimal("0.01")),
            11: Decimal("248.95"),
            20: Decimal("523.90"),
            20.01: Decimal("524.2185").quantize(Decimal("0.01")),
            30: Decimal("842.40"),
            30.01: Decimal("842.7365").quantize(Decimal("0.01")),
            40: Decimal("1178.90"),
            40.01: Decimal("1179.26"),
            45: Decimal("1358.90"),
        }
        for volume, expected in cases.items():
            with self.subTest(volume=volume):
                actual = calculate_bill(volume)["total"]
                self.assertEqual(actual, expected)
