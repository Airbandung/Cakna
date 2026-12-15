import re
from enrichment.constant import SKILL_ALIASES


PROGRAMMING_LANGUAGE = (
    r"(?:python|java|javascript|typescript|scala|rust|php|ruby|"
    r"kotlin|swift|c(?:\+\+|#|/c\+\+)?|\.net|nodejs)"
)
LANGUAGE_SEPARATOR = r"(?:\s*[,/;|&]\s*(?:(?:and|or)\s+)?|\s+(?:and|or)\s+)"
GO_TOKEN = r"go(?!\w)(?!\s*(?:-\s*)?(?:to|live|getter|beyond|further|ahead|through)\b)"
GO_LANGUAGE_PATTERN = re.compile(
    r"(?<!\w)(?:"
    r"go\s*(?:\(\s*)?(?:programming|language|developer|engineer|development)\b"
    r"|(?:programming\s+(?:languages?|in|with)|cod(?:e|ing)\s+in|"
    r"languages?\s+(?:like|such\s+as))"
    rf"\s*:?\s*{GO_TOKEN}"
    rf"|{GO_TOKEN}{LANGUAGE_SEPARATOR}{PROGRAMMING_LANGUAGE}(?!\w)"
    rf"|{PROGRAMMING_LANGUAGE}{LANGUAGE_SEPARATOR}{GO_TOKEN}"
    r")",
    re.IGNORECASE,
)


def extract_skills_from_text(text):

    if not text:
        return []

    text = text.lower()

    found = set()

    if GO_LANGUAGE_PATTERN.search(text):
        found.add("Go")

    for keyword, skill_name in SKILL_ALIASES.items():

        pattern = (
            r"(?<!\w)"
            + re.escape(keyword)
            + r"(?!\w)"
        )

        if re.search(pattern, text):
            found.add(skill_name)

    return list(found)