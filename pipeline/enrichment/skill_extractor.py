import re
from functools import lru_cache
from typing import Iterable, List, NamedTuple


PROGRAMMING_LANGUAGE = (
    r"(?:python|java|javascript|typescript|scala|rust|php|ruby|"
    r"kotlin|swift|c(?:\+\+|#|/c\+\+)?|\.net|nodejs)"
)
LANGUAGE_SEPARATOR = r"(?:\s*[,/;|&]\s*(?:(?:and|or)\s+)?|\s+(?:and|or)\s+)"
NETWORK_CONTEXT = re.compile(
    r"(?<!\w)(?:network(?:s|ing)?|routers?|firewalls?|switch(?:es)?|"
    r"ethernet|tcp/ip|lan|wan|wi-?fi)(?!\w)",
    re.IGNORECASE,
)


class SkillAlias(NamedTuple):
    skill_id: int
    alias: str
    skill_name: str
    match_type: str


@lru_cache(maxsize=128)
def go_language_pattern(alias: str) -> re.Pattern:
    go_token = (
        re.escape(alias)
        + r"(?!\w)(?!\s*(?:-\s*)?(?:to|live|getter|beyond|further|ahead|through)\b)"
    )
    return re.compile(
        r"(?<!\w)(?:"
        + re.escape(alias)
        + r"\s*(?:\(\s*)?(?:programming|language|developer|engineer|development)\b"
        + r"|(?:programming\s+(?:languages?|in|with)|cod(?:e|ing)\s+in|"
        + r"languages?\s+(?:like|such\s+as))"
        + rf"\s*:?\s*{go_token}"
        + rf"|{go_token}{LANGUAGE_SEPARATOR}{PROGRAMMING_LANGUAGE}(?!\w)"
        + rf"|{PROGRAMMING_LANGUAGE}{LANGUAGE_SEPARATOR}{go_token}"
        + r")",
        re.IGNORECASE,
    )


def has_network_context(text: str, alias: str) -> bool:
    alias_pattern = re.compile(r"(?<!\w)" + re.escape(alias) + r"(?!\w)")
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", text):
        for match in alias_pattern.finditer(sentence):
            after = sentence[match.end():]
            if alias in {"switch", "switches"} and re.match(
                r"\s+(?:between|to|from)\b", after
            ):
                continue
            context = sentence[:match.start()] + " " + after
            if NETWORK_CONTEXT.search(context):
                return True
    return False


def extract_skills_from_text(
    text: str,
    skill_aliases: Iterable[SkillAlias],
) -> List[str]:

    if not text:
        return []

    text = text.lower()

    found = set()

    for skill_alias in skill_aliases:
        if skill_alias.match_type == "go_language":
            matched = go_language_pattern(skill_alias.alias).search(text)
        elif skill_alias.match_type == "network_context":
            matched = has_network_context(text, skill_alias.alias.lower())
        elif skill_alias.match_type == "whole_word":
            pattern = (
                r"(?<!\w)"
                + re.escape(skill_alias.alias.lower())
                + r"(?!\w)"
            )
            matched = re.search(pattern, text)
        else:
            raise ValueError(
                f"Unsupported skill alias match type: {skill_alias.match_type}"
            )

        if matched:
            found.add(skill_alias.skill_name)

    return sorted(found)