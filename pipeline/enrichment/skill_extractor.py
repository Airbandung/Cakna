import re
from functools import lru_cache
from typing import Iterable, List, NamedTuple, Optional, Sequence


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
EXCEL_VERB_PREFIX = re.compile(
    r"(?<!\w)(?:to|will|can|could|must|should|would|may|might|who|that|"
    r"also|truly|really|always|consistently|strive(?:s|ing)?|want(?:s)?|"
    r"help(?:ing|s)?)\s+$",
    re.IGNORECASE,
)
EXCEL_VERB_SUFFIX = re.compile(
    r"\s+(?:in|at|as|within|under)\b",
    re.IGNORECASE,
)
EXCEL_CONTEXT = re.compile(
    r"(?<!\w)(?:ms|microsoft|office|word|powerpoint|google\s+sheets?|"
    r"spreadsheets?|workbooks?|worksheets?|vlookup|xlookup|pivot(?:\s+tables?)?|"
    r"macros?|vba|formulas?|power\s*bi|tableau|sql|csv|xlsx?|reporting|"
    r"dashboards?|data\s+entry|proficiency|proficient|advanced|intermediate|"
    r"skills?|functions?|charts?)(?!\w)",
    re.IGNORECASE,
)
SENTENCE_SPLIT_PATTERN = re.compile(r"(?<=[.!?])\s+|\n+")
SWITCH_VERB_PATTERN = re.compile(r"\s+(?:between|to|from)\b")


class SkillAlias(NamedTuple):
    skill_id: int
    alias: str
    skill_name: str
    match_type: str


class CompiledSkillAlias(NamedTuple):
    skill_id: int
    alias_lower: str
    skill_name: str
    match_type: str
    pattern: re.Pattern


@lru_cache(maxsize=1024)
def whole_word_pattern(alias: str) -> re.Pattern:
    return re.compile(r"(?<!\w)" + re.escape(alias) + r"(?!\w)")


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


def compile_skill_aliases(
    skill_aliases: Iterable[SkillAlias],
) -> List[CompiledSkillAlias]:
    compiled: List[CompiledSkillAlias] = []
    for skill_alias in skill_aliases:
        alias_lower = skill_alias.alias.lower()
        if skill_alias.match_type == "go_language":
            pattern = go_language_pattern(alias_lower)
        elif skill_alias.match_type in {
            "whole_word",
            "network_context",
            "excel_context",
        }:
            pattern = whole_word_pattern(alias_lower)
        else:
            raise ValueError(
                f"Unsupported skill alias match type: {skill_alias.match_type}"
            )
        compiled.append(
            CompiledSkillAlias(
                skill_id=skill_alias.skill_id,
                alias_lower=alias_lower,
                skill_name=skill_alias.skill_name,
                match_type=skill_alias.match_type,
                pattern=pattern,
            )
        )
    return compiled


def has_network_context(
    text: str,
    alias: str,
    sentences: Optional[Sequence[str]] = None,
    alias_pattern: Optional[re.Pattern] = None,
) -> bool:
    pattern = alias_pattern or whole_word_pattern(alias)
    if sentences is None:
        sentences = SENTENCE_SPLIT_PATTERN.split(text)
    for sentence in sentences:
        if alias not in sentence:
            continue
        for match in pattern.finditer(sentence):
            after = sentence[match.end():]
            if alias in {"switch", "switches"} and SWITCH_VERB_PATTERN.match(after):
                continue
            context = sentence[:match.start()] + " " + after
            if NETWORK_CONTEXT.search(context):
                return True
    return False


def has_excel_context(
    text: str,
    alias: str,
    sentences: Optional[Sequence[str]] = None,
    alias_pattern: Optional[re.Pattern] = None,
) -> bool:
    pattern = alias_pattern or whole_word_pattern(alias)
    if sentences is None:
        sentences = SENTENCE_SPLIT_PATTERN.split(text)
    for sentence in sentences:
        if alias not in sentence:
            continue
        for match in pattern.finditer(sentence):
            before = sentence[:match.start()]
            after = sentence[match.end():]
            if EXCEL_VERB_PREFIX.search(before) or EXCEL_VERB_SUFFIX.match(after):
                continue
            context = before + " " + after
            if EXCEL_CONTEXT.search(context):
                return True
    return False


def extract_skill_ids_from_compiled(
    text: str,
    compiled_aliases: Sequence[CompiledSkillAlias],
) -> set[int]:
    if not text:
        return set()

    text_lower = text.lower()
    found: set[int] = set()
    sentences: Optional[List[str]] = None

    for alias in compiled_aliases:
        if alias.skill_id in found:
            continue
        if alias.alias_lower not in text_lower:
            continue

        if alias.match_type == "whole_word" or alias.match_type == "go_language":
            matched = bool(alias.pattern.search(text_lower))
        elif alias.match_type == "network_context":
            if sentences is None:
                sentences = SENTENCE_SPLIT_PATTERN.split(text_lower)
            matched = has_network_context(
                text_lower,
                alias.alias_lower,
                sentences=sentences,
                alias_pattern=alias.pattern,
            )
        elif alias.match_type == "excel_context":
            if sentences is None:
                sentences = SENTENCE_SPLIT_PATTERN.split(text_lower)
            matched = has_excel_context(
                text_lower,
                alias.alias_lower,
                sentences=sentences,
                alias_pattern=alias.pattern,
            )
        else:
            raise ValueError(
                f"Unsupported skill alias match type: {alias.match_type}"
            )

        if matched:
            found.add(alias.skill_id)

    return found


def extract_skills_from_text(
    text: str,
    skill_aliases: Iterable[SkillAlias],
) -> List[str]:

    if not text:
        return []

    text_lower = text.lower()
    sentences: Optional[List[str]] = None
    found = set()

    for skill_alias in skill_aliases:
        alias_lower = skill_alias.alias.lower()
        if skill_alias.match_type not in {
            "go_language",
            "network_context",
            "excel_context",
            "whole_word",
        }:
            raise ValueError(
                f"Unsupported skill alias match type: {skill_alias.match_type}"
            )
        if alias_lower not in text_lower:
            continue

        if skill_alias.match_type == "go_language":
            matched = go_language_pattern(alias_lower).search(text_lower)
        elif skill_alias.match_type == "network_context":
            if sentences is None:
                sentences = SENTENCE_SPLIT_PATTERN.split(text_lower)
            matched = has_network_context(
                text_lower,
                alias_lower,
                sentences=sentences,
            )
        elif skill_alias.match_type == "excel_context":
            if sentences is None:
                sentences = SENTENCE_SPLIT_PATTERN.split(text_lower)
            matched = has_excel_context(
                text_lower,
                alias_lower,
                sentences=sentences,
            )
        else:
            matched = whole_word_pattern(alias_lower).search(text_lower)

        if matched:
            found.add(skill_alias.skill_name)

    return sorted(found)