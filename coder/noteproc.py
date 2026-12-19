"""Turn a consultation into queries without discarding the original note.

Negated sentences stay in `original`. Exclusion clauses are copied aside so a
retrieval query can omit them, and phrases such as 'without complication'
stay in the assessment.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from coder.sections import extract_assessment

_SUSPECT = re.compile(
    r"(?i)(?:\?|\b(?:possible|possibly|suspected|suspect|likely|query|probable|presumed)\b)"
)
_HISTORY = re.compile(
    r"(?i)\b(?:known|history of|h/o|hx of|previous|previously|past medical|"
    r"pmhx|pmh|longstanding|background of)\b"
)
_FAMILY = re.compile(
    r"(?i)\b(?:family history|fhx|\bfh\b|mother|father|sister|brother|"
    r"sibling|maternal|paternal)\b"
)
_SPEC = re.compile(
    r"(?i)\b(?:acute|chronic|severe|mild|moderate|left|right|bilateral|"
    r"upper|lower|uncomplicated|exacerbation)\b"
)


@dataclass
class ProcessedNote:
    original: str
    assessment: str
    confirmed: list[str] = field(default_factory=list)
    suspected: list[str] = field(default_factory=list)
    ruled_out: list[str] = field(default_factory=list)
    historical: list[str] = field(default_factory=list)
    family_history: list[str] = field(default_factory=list)
    queries: list[str] = field(default_factory=list)


def _clauses(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?;])\s+|\n+", text or "")
    return [part.strip(" \t-") for part in parts if len(part.strip()) >= 3]


def process_note(text: str) -> ProcessedNote:
    original = text or ""
    extracted = extract_assessment(original)
    confirmed: list[str] = []
    suspected: list[str] = []
    for clause in extracted.clauses:
        if _SUSPECT.search(clause):
            suspected.append(clause)
        else:
            confirmed.append(clause)
    historical = [clause for clause in _clauses(original) if _HISTORY.search(clause)]
    family = [clause for clause in _clauses(original) if _FAMILY.search(clause)]
    queries: list[str] = []
    if extracted.assessment:
        queries.append(extracted.assessment)
    if confirmed:
        joined = "; ".join(confirmed)
        if joined != extracted.assessment:
            queries.append(joined)
    specifics = []
    seen = set()
    for token in _SPEC.findall(extracted.assessment):
        key = token.casefold()
        if key not in seen:
            seen.add(key)
            specifics.append(token.casefold())
    if extracted.assessment and specifics:
        queries.append(f"{extracted.assessment} {' '.join(specifics)}")
    if not queries and original.strip():
        queries.append(re.sub(r"\s+", " ", original).strip()[:500])
    return ProcessedNote(
        original=original,
        assessment=extracted.assessment,
        confirmed=confirmed,
        suspected=suspected,
        ruled_out=list(extracted.excluded),
        historical=historical[:6],
        family_history=family[:6],
        queries=queries[:4],
    )
