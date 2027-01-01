"""Read pay amounts, currency and pay period from text."""

import html
import re
from typing import Iterator, Optional, Tuple

PERIOD_KEYWORDS = {
    "per month": "month",
    "monthly": "month",
    "p.m.": "month",
    "p.m": "month",
    "/month": "month",
    "per annum": "year",
    "per year": "year",
    "annually": "year",
    "yearly": "year",
    "p.a.": "year",
    "p.a": "year",
    "/year": "year",
    "per day": "day",
    "daily": "day",
    "/day": "day",
    "per hour": "hour",
    "hourly": "hour",
    "/hour": "hour",
}

SALARY_LABEL_PATTERN = re.compile(
    r"\b(?:"
    r"(?:expected|basic|base|monthly|annual|yearly)\s+salary"
    r"|salary\s+(?:range|expectation|package)"
    r"|salary"
    r")\b",
    re.IGNORECASE,
)
SALARY_AMOUNT = (
    r"(?:\d{1,3}(?:[, \u00a0]\d{3})+|\d+)(?:\.\d+)?(?:\s*[kK])?"
)
SALARY_VALUE_PATTERN = re.compile(
    r"^\s*(?:(?:[:=]\s*|[-–—]\s*|"
    r"(?:is|of|between|from|starting\s+from|ranging\s+from|up\s+to|below|around|at|"
    r"will\s+be|for\s+this\s+(?:position|role))\s+|"
    r"per\s+(?:month|annum|year|day|hour)\s+))*"
    r"(?P<value>(?:(?:MYR|RM|SGD|\$)\s*)?"
    + SALARY_AMOUNT
    + r"(?:\s*(?:-|–|—|to)\s*(?:(?:MYR|RM|SGD|\$)\s*)?"
    + SALARY_AMOUNT
    + r")?(?:\s*(?:per\s+(?:month|annum|year|day|hour)|"
    r"monthly|annually|yearly|daily|hourly|p\.m\.?|p\.a\.?))?)",
    re.IGNORECASE,
)

# "3 - 5k": the "k" is written once but belongs to both numbers.
SHARED_K_PATTERN = re.compile(
    r"(?<![\d.,])(?P<low>\d+(?:\.\d{1,2})?)"
    r"(?P<separator>\s*(?:-|–|—|to)\s*(?:(?:MYR|RM|SGD|USD|\$)\s*)?)"
    r"(?P<high>\d+(?:\.\d{1,2})?)(?=\s*k\b)",
    re.IGNORECASE,
)

# Pay stated without a label before it. Both forms must name the currency.
UNLABELLED_RANGE_PATTERN = re.compile(
    r"(?<![A-Za-z])(?P<value>(?:MYR|RM)\s*(?P<low>" + SALARY_AMOUNT + r")"
    r"\s*(?:-|–|—|to)\s*(?:(?:MYR|RM)\s*)?(?P<high>" + SALARY_AMOUNT + r")"
    r"(?:\s*(?:/|per\s+)(?:month|annum|year|day|hour))?)(?![\d,.]*\d)",
    re.IGNORECASE,
)
AMOUNT_THEN_LABEL_PATTERN = re.compile(
    r"(?<![A-Za-z])(?P<value>(?:MYR|RM)\s*" + SALARY_AMOUNT + r")\s+"
    r"(?:basic|base|monthly)\s+salary\b",
    re.IGNORECASE,
)
NOT_SALARY_PATTERN = re.compile(
    r"\b(?:allowance|bonus|claims?|subsid\w+|incentives?|commission|sales|revenue|"
    r"project|value|fund|grant|funding|budget\s+of|insurance|coverage|reimburs\w+)\b",
    re.IGNORECASE,
)
# Monthly pay outside this range is more likely to be some other amount.
UNLABELLED_RANGE_LIMITS = (1500, 50000)


def parse_amount(value: str) -> float:
    """Convert a salary amount into a numeric value."""

    value = value.strip().upper()
    has_k = value.endswith("K")

    if has_k:
        value = value[:-1]

    # European thousands format: 15.000 -> 15000
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", value):
        number = float(value.replace(".", ""))
    else:
        number = float(value.replace(",", "").replace(" ", "").replace("\xa0", ""))

    if has_k:
        number *= 1000

    return number


def _expand_shared_k(text: str) -> str:
    """Turn '3 - 5k' into '3k - 5k'."""
    def expand(match: re.Match) -> str:
        # "800 - 1.5k" already states its low end in full.
        if float(match["low"]) >= float(match["high"]):
            return match[0]
        return f"{match['low']}k{match['separator']}{match['high']}"

    return SHARED_K_PATTERN.sub(expand, text)


def detect_salary_currency(salary_text: Optional[str]) -> Optional[str]:
    """Detect currency only when explicitly identifiable."""

    if not salary_text:
        return None

    text = str(salary_text).upper()

    # Detect RM and MYR, including prefixes without spaces.
    if re.search(r"(?<![A-Z])(?:MYR|RM)(?=\s*\d)", text):
        return "MYR"

    if re.search(r"(?<![A-Z])SGD(?=\s*\d)", text):
        return "SGD"

    if re.search(r"(?<![A-Z])USD(?=\s*\d)", text):
        return "USD"

    # Dollar symbols are ambiguous.
    return None

def parse_salary(
    salary_text: Optional[str],
) -> Tuple[Optional[float], Optional[float], Optional[str]]:
    """
    Return:
        salary_min
        salary_max
        salary_period

    Original salary text remains preserved in metadata.
    """

    if not salary_text or not str(salary_text).strip():
        return None, None, None

    salary_text = str(salary_text).strip()
    lower = salary_text.lower()

    period = next(
        (
            value
            for keyword, value in PERIOD_KEYWORDS.items()
            if keyword in lower
        ),
        None,
    )

    # Extract the salary expression before unrelated numbers.
    salary_expression = re.split(
        r"\s*[+;]\s*",
        salary_text,
        maxsplit=1,
    )[0]

    # Remove parenthetical notes.
    salary_expression = re.sub(
        r"\([^)]*\)",
        "",
        salary_expression,
    )

    salary_expression = _expand_shared_k(salary_expression)
    pattern = r"(?<!\d)" + SALARY_AMOUNT

    matches = re.findall(pattern, salary_expression)

    if not matches:
        return None, None, period

    try:
        amounts = [parse_amount(value) for value in matches[:2]]
    except ValueError:
        return None, None, period

    # Upper-limit salary: "Up to RM 8,000"
    if re.search(r"\b(?:up\s+to|below)\b", salary_expression, re.IGNORECASE):
        return None, amounts[0], period

    if len(amounts) >= 2:
        return min(amounts[0], amounts[1]), max(amounts[0], amounts[1]), period

    return amounts[0], amounts[0], period


def _unlabelled_salaries(line: str) -> Iterator[str]:
    """Find ringgit amounts that look like pay even without a 'salary' label."""
    for match in AMOUNT_THEN_LABEL_PATTERN.finditer(line):
        yield match["value"]
    for match in UNLABELLED_RANGE_PATTERN.finditer(line):
        low, high = parse_amount(match["low"]), parse_amount(match["high"])
        minimum, maximum = UNLABELLED_RANGE_LIMITS
        context = line[max(0, match.start() - 40) : match.end() + 25]
        if minimum <= low <= high <= maximum and not NOT_SALARY_PATTERN.search(context):
            yield match["value"]


def parse_salary_from_description(
    description: Optional[str],
) -> Tuple[Optional[float], Optional[float], Optional[str], Optional[str]]:
    """Extract labelled pay, or else an unlabelled ringgit range that looks like pay."""

    if not description or not description.strip():
        return None, None, None, None

    text = html.unescape(description).replace("\xa0", " ")
    text = re.sub(
        r"<(?:br\s*/?|li\b[^>]*|/(?:p|div|li|ul|ol|h[1-6])\s*)>",
        "\n",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"<[^>]+>", " ", text)

    candidates = set()
    unlabelled = set()
    for raw_line in text.splitlines():
        line = re.sub(r"\s+", " ", raw_line.replace("*", "")).strip()
        line = _expand_shared_k(line)
        for salary_text in _unlabelled_salaries(line):
            unlabelled.add(
                (*parse_salary(salary_text), detect_salary_currency(salary_text))
            )
        for label in SALARY_LABEL_PATTERN.finditer(line):
            suffix = line[label.end():]
            value = SALARY_VALUE_PATTERN.match(suffix)
            if value is None:
                continue

            salary_text = f"{label.group(0)} {value.group(0)}"
            minimum, maximum, period = parse_salary(salary_text)
            if minimum is None and maximum is None:
                continue

            has_currency_marker = bool(
                re.search(r"\b(?:MYR|RM|SGD)(?=\s*\d)|\$", salary_text, re.IGNORECASE)
            )
            has_range = bool(
                re.search(r"(?:-|–|—|\bto\b)", value.group("value"), re.IGNORECASE)
            )
            has_specific_label = bool(
                re.search(
                    r"\b(?:expected|basic|base|monthly|annual|yearly)\s+salary\b"
                    r"|\bsalary\s+(?:range|expectation|package)\b",
                    label.group(0),
                    re.IGNORECASE,
                )
            )
            if not (has_currency_marker or period or has_range or has_specific_label):
                continue

            remainder = suffix[value.end():]
            if re.match(r"\s*(?:(?:years?|yrs?)\b|%)", remainder, re.IGNORECASE):
                continue

            candidates.add(
                (
                    minimum,
                    maximum,
                    period,
                    detect_salary_currency(salary_text),
                )
            )

    candidates = candidates or unlabelled
    if len(candidates) == 1:
        return next(iter(candidates))
    return None, None, None, None

