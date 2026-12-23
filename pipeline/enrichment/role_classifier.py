import re
from dataclasses import dataclass
from typing import List, Optional, Pattern, Sequence, Tuple

QA_QC_PATTERN = re.compile(r"(?<!\w)qa/qc(?!\w)", re.IGNORECASE)
QA_QC_TECH_CONTEXT_PATTERNS = [
    re.compile(r"(?<!\w)" + keyword + r"(?!\w)", re.IGNORECASE)
    for keyword in ("software", "automation", "test", "testing", "selenium")
]
IT_TECHNICIAN_TITLE_PATTERNS = [
    re.compile(r"(?<!\w)" + keyword + r"(?!\w)", re.IGNORECASE)
    for keyword in ("it technician", "technician")
]
IT_TECHNICIAN_DESCRIPTION_PATTERNS = [
    re.compile(r"(?<!\w)" + keyword + r"(?!\w)", re.IGNORECASE)
    for keyword in (
        "information technology",
        "it helpdesk",
        "it repair",
        "computer hardware",
        "network security",
    )
]
QA_SOFTWARE_TITLE_PATTERNS = [
    re.compile(r"(?<!\w)" + keyword + r"(?!\w)", re.IGNORECASE)
    for keyword in (
        "software",
        "automation",
        "test",
        "testing",
        "selenium",
        "playwright",
        "cypress",
        "api",
        "regression",
        "mobile app",
        "web app",
    )
]
QA_SOFTWARE_DESCRIPTION_PATTERNS = [
    re.compile(r"(?<!\w)" + keyword + r"(?!\w)", re.IGNORECASE)
    for keyword in (
        "software",
        "test case",
        "test cases",
        "automated testing",
        "test automation",
        "selenium",
        "playwright",
        "cypress",
        "api",
        "mobile application",
        "web application",
        "regression testing",
        "ci/cd",
    )
]


@dataclass(frozen=True)
class RoleRule:
    role_id: int
    name: str
    includes: Sequence[Pattern]
    excludes: Sequence[Pattern]
    contexts: Sequence[Pattern]


def _compile_keywords(keywords: Sequence[str]) -> List[Pattern]:
    if any(not keyword.strip() for keyword in keywords):
        raise ValueError("Role catalog keywords must not be empty.")
    return [
        re.compile(r"(?<!\w)" + re.escape(keyword) + r"(?!\w)", re.IGNORECASE)
        for keyword in keywords
    ]


def classify_role(
    title: Optional[str],
    rules: Sequence[RoleRule],
    description: Optional[str] = None,
) -> Tuple[Optional[str], float]:
    if not title:
        return None, 0.0

    qa_rule = next((rule for rule in rules if rule.name == "QA Engineer"), None)
    if qa_rule is not None and any(
        pattern.search(title) for pattern in qa_rule.includes
    ):
        explicit_title_context = any(
            pattern.search(title) for pattern in QA_SOFTWARE_TITLE_PATTERNS
        )
        description_context = bool(description) and any(
            pattern.search(description) for pattern in QA_SOFTWARE_DESCRIPTION_PATTERNS
        )

        if explicit_title_context or description_context:
            return "QA Engineer", 1.0
        if description is None:
            return "QA Engineer", 1.0
        return None, 0.0

    if QA_QC_PATTERN.search(title) and any(
        pattern.search(title) for pattern in QA_QC_TECH_CONTEXT_PATTERNS
    ):
        if any(rule.name == "QA Engineer" for rule in rules):
            return "QA Engineer", 1.0

    if (
        any(rule.name == "IT Support" for rule in rules)
        and any(pattern.search(title) for pattern in IT_TECHNICIAN_TITLE_PATTERNS)
        and description
        and sum(
            bool(pattern.search(description))
            for pattern in IT_TECHNICIAN_DESCRIPTION_PATTERNS
        ) >= 2
    ):
        return "IT Support", 1.0

    for rule in rules:
        if not any(pattern.search(title) for pattern in rule.includes):
            continue
        if rule.contexts and not any(
            pattern.search(title) for pattern in rule.contexts
        ):
            continue
        if any(pattern.search(title) for pattern in rule.excludes):
            continue
        return rule.name, 1.0

    return None, 0.0
