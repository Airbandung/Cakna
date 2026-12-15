from transformation.salary_parser import detect_salary_currency, parse_salary
from transformation.salary_parser import parse_salary


test_cases = [
    ("RM 3,000 – RM 4,500 per month", (3000, 4500, "month")),
    ("RM 5,000 per month", (5000, 5000, "month")),
    ("RM 120 per day", (120, 120, "day")),
    ("$6000.0 - $8000.0 p.m.", (6000, 8000, "month")),
    ("$3500 - $5k p.m.", (3500, 5000, "month")),
    ("RM 15.000 – RM 22.500 per month", (15000, 22500, "month")),
    ("RM 1,601.60 – RM 2,142.20 per month", (1601.60, 2142.20, "month")),
    ("Up to $8000.0 p.m.", (None, 8000, "month")),
    ("Negotiable", (None, None, None)),
    ("Competitive remuneration and benefits", (None, None, None)),
    (None, (None, None, None)),

    # Additional edge cases
    ("RM 7.5K - RM 10K", (7500, 10000, None)),
    ("$2500 - $5k p.a.", (2500, 5000, "year")),
    ("RM 800 – RM 1.000 per month", (800, 1000, "month")),
    ("Up to RM 5,000 per month", (None, 5000, "month")),
    ("RM 3,000 - RM 4,500", (3000, 4500, None)),
    ("Attractive remuneration package", (None, None, None)),
    ("", (None, None, None)),
    ("RM8k - RM10k", (8000, 10000, None)),
    ("RM15K - RM18.5K", (15000, 18500, None)),
    ("RM8,000 - RM10,000", (8000, 10000, None)),
    ("MYR 8,000 - MYR10,000 Monthly .", (8000, 10000, "month")),
    ("RM18,000 - RM20,000", (18000, 20000, None)),
    ("MYR 9k - MYR 13k p.m.", (9000, 13000, "month")),
    ("RM 5,000 + 13th month bonus", (5000, 5000, None)),
    ("RM 5,000 (3 years experience required)", (5000, 5000, None)),
    ("RM 4,000 - RM 6,000 + RM 500 allowance", (4000, 6000, None)),
    ("Up to RM 8,000 + 13th month bonus", (None, 8000, None)),

]


passed = 0

for salary_text, expected in test_cases:
    actual = parse_salary(salary_text)

    if actual == expected:
        print(f"PASS: {salary_text}")
        passed += 1
    else:
        print(f"FAIL: {salary_text}")
        print(f"  Expected: {expected}")
        print(f"  Actual:   {actual}")

print(f"\nResult: {passed}/{len(test_cases)} tests passed.")

# Currency detection tests

currency_tests = [
    ("RM 5,000 per month", "MYR"),
    ("MYR 8,000 - MYR 10,000", "MYR"),
    ("RM8k - RM10k", "MYR"),
    ("SGD 5,000 per month", "SGD"),
    ("$5,000 - $8,000", None),
    ("$10000.0 - $12000.0 p.m.", None),
    ("15000", None),
    ("30k-35k", None),
    ("Negotiable", None),
    (None, None),
]

print("\n========== CURRENCY TESTS ==========")

currency_passed = 0

for salary, expected in currency_tests:
    actual = detect_salary_currency(salary)

    if actual == expected:
        print(f"PASS: {salary} -> {actual}")
        currency_passed += 1
    else:
        print(f"FAIL: {salary}")
        print(f"  Expected: {expected}")
        print(f"  Actual:   {actual}")

print(f"\nCurrency result: {currency_passed}/{len(currency_tests)} tests passed.")
