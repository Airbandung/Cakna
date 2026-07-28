import re
from transformation.constant import PERIOD_KEYWORDS

def parse_salary(salary_text):
    """
    Parse salary strings into:
        salary_min
        salary_max
        salary_period

    Examples:
        RM 3,000 – RM 4,500 per month
        RM 5,000 per month
        RM 120 per day
        Negotiable
    """

    if not salary_text:
        return None, None, None

    salary_text = salary_text.strip()

    # Detect pay period
    period = None

    lower = salary_text.lower()

    period = next(
        (value for keyword, value in PERIOD_KEYWORDS.items() if keyword in lower),
        None,
    )

    # Extract all numbers
    numbers = re.findall(r"\d[\d,]*", salary_text)

    numbers = [
        int(n.replace(",", ""))
        for n in numbers
    ]


    if len(numbers) >= 2:

        return (
            numbers[0],
            numbers[1],
            period
        )

    elif len(numbers) == 1:

        return (
            numbers[0],
            numbers[0],
            period
        )

    return None, None, period
    