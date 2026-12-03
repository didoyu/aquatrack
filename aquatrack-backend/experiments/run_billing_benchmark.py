"""Export measured actual Django billing-service boundary tests."""

import json
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

import django


ROOT = Path(__file__).resolve().parent
BACKEND = ROOT.parent
OUTPUT = ROOT / "output"

import sys
sys.path.insert(0, str(BACKEND))

def main():
    import os
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    django.setup()
    from billing.services import calculate_bill

    volumes = [
        0, 9.99, 10, 10.01, 11, 19.99, 20, 20.01, 27,
        29.99, 30, 30.01, 39.99, 40, 40.01, 45, 45.75,
    ]

    def reference(volume):
        cum = Decimal(str(volume))
        total = Decimal("218.40")
        if cum > 10:
            total += min(cum - Decimal("10"), Decimal("10")) * Decimal("30.55")
        if cum > 20:
            total += min(cum - Decimal("20"), Decimal("10")) * Decimal("31.85")
        if cum > 30:
            total += min(cum - Decimal("30"), Decimal("10")) * Decimal("33.65")
        if cum > 40:
            total += (cum - Decimal("40")) * Decimal("36.00")
        return total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    rows = []
    for volume in volumes:
        actual = calculate_bill(volume)["total"]
        expected = reference(volume)
        absolute_error = abs(actual - expected)
        percentage_error = (
            float(absolute_error / expected * 100) if expected != 0 else 0.0
        )
        rows.append({
            "volume_cubic_m": volume,
            "expected_bill_php": float(expected),
            "actual_bill_php": float(actual),
            "absolute_error_php": float(absolute_error),
            "percentage_error": percentage_error,
            "accuracy_percent": 100.0 - percentage_error,
            "pass": actual == expected,
        })
    report = {
        "source": "actual billing.services.calculate_bill",
        "rate_schedule": "COWD 2025 1/2-inch residential",
        "row_count": len(rows),
        "passed": sum(row["pass"] for row in rows),
        "failed": sum(not row["pass"] for row in rows),
        "largest_absolute_error_php": max(row["absolute_error_php"] for row in rows),
        "rows": rows,
    }
    (OUTPUT / "billing_actual_test_results.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
