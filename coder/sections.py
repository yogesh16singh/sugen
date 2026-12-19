"""Pull the current assessment out of a consultation note.

Typed notes usually carry Imp/Dx/A labels. Ambient transcripts state the
diagnosis in the clinician's wording ("this is...", "we call it...").
Exclusion clauses are separated and kept, not deleted from the note.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_LABEL_LINE = re.compile(
    r"(?im)^[ \t]*(assessment|impression|diagnosis|diagnoses|imp|dx|a)\s*[:\-]\s*(.+)$"
)
_INLINE_SHORT = re.compile(
    r"(?i)(?:^|[\n.;])\s*(imp|dx)\s*[:\-]?\s+([^\n]+)"
)
_INLINE_LONG = re.compile(
    r"(?i)(?:^|[\n.;])\s*(assessment|impression|diagnosis|diagnoses)\s*[:\-]\s*([^\n]+)"
)
_AMBIENT = (
    re.compile(r"(?i)\bthis is (?:what we call )?(?:an |a )?([^.\n?]{3,180})"),
    re.compile(r"(?i)\bwhat you have is ([^.\n?]{3,180})"),
    re.compile(r"(?i)\bwe call it ([^.\n?]{3,140})"),
    re.compile(r"(?i)\bi think this is (?:an |a )?([^.\n?]{3,180})"),
    re.compile(r"(?i)\bthis looks like (?:an |a )?([^.\n?]{3,180})"),
    re.compile(r"(?i)\bso this is (?:an |a )?([^.\n?]{3,180})"),
    re.compile(r"(?i)\bdiagnos(?:is|ed) (?:is |as |of )?(?:an |a )?([^.\n?]{3,180})"),
    re.compile(
        r"(?i)\bit(?: is|'s|’s) (?:an |a )?"
        r"((?:acute|chronic|primary|severe|moderate|mild|uncomplicated) [^.\n?]{3,160})"
    ),
    re.compile(
        r"(?i)\bit(?: is|'s|’s) (?:an |a )?"
        r"([^.\n?]{0,50}(?:itis|osis|asis|aemia|emia|disease|syndrome|infection|"
        r"failure|attack|ulcer|asthma|pneumonia|malaria|diabetes|hypertension|"
        r"gout|tuberculosis|abscess|fever)[^.\n?]{0,50})"
    ),
    re.compile(
        r"(?i)\b(?:consistent with|suggestive of|in keeping with|shows|showed|show)\s+"
        r"(?:an |a )?([^.\n?]{3,160})"
    ),
)
_TREATMENT_CUT = re.compile(
    r"(?i)\b(start|started|give|given|giving|prescribe|prescribed|advised|"
    r"counsel(?:led|ing)?|refer(?:red|ral)?|return if|come back|review in|"
    r"we'll give|i'll give|i am giving|i'm giving)\b"
)
_EXCLUSION = re.compile(
    r"(?i)\b(excluded|ruled out|rule out|no evidence of|negative for|"
    r"not suggestive|unlikely|denied|denies|free of|without evidence|"
    r"has been excluded|was excluded)\b"
)
_LEADING_NEG = re.compile(r"(?i)^(?:not|no|without|negative)\b")
_KEEP_DESPITE_NEG = re.compile(
    r"(?i)without complication|no complication|uncomplicated|without mention|"
    r"not specified|site not|organism not"
)
_CLAUSE_SPLIT = re.compile(r"(?i)\s*(?:,|;|\band\b|\bbut\b)\s*")
_BAD_AMBIENT = re.compile(
    r"(?i)^(ok|okay|yes|no|fine|normal|good|the same|a bit|just|really|very|so|not|"
    r"me|you|him|her|us|them|that|this|it)\b"
)


@dataclass
class ExtractedNote:
    assessment: str
    clauses: list[str] = field(default_factory=list)
    excluded: list[str] = field(default_factory=list)
    labeled: bool = False


def _cut_treatment(text: str) -> str:
    match = _TREATMENT_CUT.search(text)
    if match and match.start() > 0:
        return text[: match.start()]
    return text


def _first_sentence(text: str) -> str:
    """Split on sentence punctuation, but keep 'E. coli' and decimals intact."""
    protected = re.sub(r"\b([A-Za-z])\.", r"\1<prd>", text.strip())
    protected = re.sub(r"(\d)\.(\d)", r"\1<prd>\2", protected)
    parts = re.split(r"[.?!]\s+", protected, maxsplit=1)
    return parts[0].replace("<prd>", ".") if parts else ""


def _clean_span(text: str) -> str:
    text = _first_sentence(text.strip(" \t-–—:"))
    text = _cut_treatment(text)
    text = re.sub(r"\s+", " ", text).strip(" .;,-")
    return text


def _split_clauses(text: str) -> tuple[list[str], list[str]]:
    kept: list[str] = []
    excluded: list[str] = []
    for part in _CLAUSE_SPLIT.split(text):
        part = part.strip(" .;,-")
        if len(part) < 3:
            continue
        if _KEEP_DESPITE_NEG.search(part):
            kept.append(part)
            continue
        if _EXCLUSION.search(part) or _LEADING_NEG.search(part):
            excluded.append(part)
            continue
        kept.append(part)
    return kept, excluded


def _add_unique(bucket: list[str], text: str) -> None:
    text = _clean_span(text)
    if len(text) < 3:
        return
    key = text.casefold()
    if any(existing.casefold() == key for existing in bucket):
        return
    bucket.append(text)


def extract_assessment(text: str) -> ExtractedNote:
    """Return positive assessment clauses and the exclusions beside them."""
    labeled: list[str] = []
    for match in _LABEL_LINE.finditer(text or ""):
        _add_unique(labeled, match.group(2))
    for pattern in (_INLINE_SHORT, _INLINE_LONG):
        for match in pattern.finditer(text or ""):
            _add_unique(labeled, match.group(2))

    ambient: list[str] = []
    if not labeled:
        for pattern in _AMBIENT:
            for match in pattern.finditer(text or ""):
                span = _clean_span(match.group(1))
                if not span or _BAD_AMBIENT.search(span):
                    continue
                if len(span.split()) < 2 and not re.search(r"(?i)itis|osis|aemia|emia|gout|asthma", span):
                    continue
                _add_unique(ambient, span)

    raw_parts = labeled or ambient
    clauses: list[str] = []
    excluded: list[str] = []
    for part in raw_parts:
        kept, dropped = _split_clauses(part)
        for clause in kept:
            _add_unique(clauses, clause)
        for clause in dropped:
            _add_unique(excluded, clause)

    assessment = "; ".join(clauses)
    return ExtractedNote(
        assessment=assessment,
        clauses=clauses,
        excluded=excluded,
        labeled=bool(labeled),
    )
