"""Normalize clinical text for retrieval.

Abbreviation expansion keeps the original token and appends the expanded
phrase, so both the short form and the ICD wording can match. Titles are
spelling-normalized only; notes are abbreviation-expanded as well.
"""

from __future__ import annotations

import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

from coder.paths import KNOWLEDGE

# Function words that dominate both notes and ICD titles. Negation and
# laterality are kept because they change the code.
STOP = frozenset(
    """
    a an the of to and or in on for by with from due at is are was were be
    been being this that these those into over under than as it its patient
    doctor today please also has have had which who whom what when where
    there their they she her his him you your we our i me my but if so very
    just about after before during within out up down off then because while
    can could would should may might will shall am do did does done been
    been not_used
    """.split()
)
STOP = frozenset(t for t in STOP if t != "not_used")

# Longer tokens that are still abbreviations rather than ordinary words.
_LONG_ABBREVS = frozenset(
    {
        "genexpert",
        "pprom",
        "nsaids",
        "cauti",
        "nstemi",
        "hba1c",
        "haart",
        "mrsa",
        "esbl",
    }
)

_PREG_MARKERS = (
    "pregnan",
    "antenatal",
    "gestation",
    "gravida",
    "trimester",
    "puerper",
    "obstetric",
    "/40",
)
_ANC = re.compile(r"(?<![a-z0-9])anc(?![a-z0-9])")


def _pregnancy_context(blob: str) -> bool:
    if any(marker in blob for marker in _PREG_MARKERS):
        return True
    return _ANC.search(blob) is not None


def fold_accents(text: str) -> str:
    text = text.replace("ß", "ss")
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _is_abbrev_key(key: str) -> bool:
    if any(ch.isdigit() for ch in key):
        return True
    if key in _LONG_ABBREVS:
        return True
    return len(key) <= 6


class Normalizer:
    def __init__(self, knowledge_dir: Path | None = None) -> None:
        root = knowledge_dir or KNOWLEDGE
        abbrev = json.loads((root / "abbreviations.json").read_text(encoding="utf-8"))
        spelling = json.loads((root / "spelling.json").read_text(encoding="utf-8"))

        phrases = sorted(abbrev["phrases"], key=lambda pair: len(pair[0]), reverse=True)
        self._phrases = [
            (re.compile(re.escape(src.lower())), dst.lower()) for src, dst in phrases
        ]

        merged: dict[str, str] = {}
        for key, value in abbrev["any_case"].items():
            if _is_abbrev_key(key) and value.lower() != key.lower():
                merged[key.lower()] = value.lower()
        for key, value in abbrev["short_safe"].items():
            if value.lower() != key.lower():
                merged[key.lower()] = value.lower()
        # Longer keys first so t2dm is expanded before dm is considered.
        ordered = sorted(
            ((key, value) for key, value in merged.items() if key != "aids"),
            key=lambda kv: len(kv[0]),
            reverse=True,
        )
        self._any = [
            (
                re.compile(rf"(?<![a-z0-9]){re.escape(key)}(?![a-z0-9])"),
                value,
            )
            for key, value in ordered
        ]

        upper = sorted(abbrev["upper_only"].items(), key=lambda kv: len(kv[0]), reverse=True)
        self._upper = [
            (
                re.compile(rf"(?<![A-Za-z0-9]){re.escape(key)}(?![A-Za-z0-9])"),
                value.lower(),
            )
            for key, value in upper
        ]
        self._upper_right = re.compile(r"(?<![A-Za-z0-9])R(?![A-Za-z0-9])")
        self._upper_left = re.compile(r"(?<![A-Za-z0-9])L(?![A-Za-z0-9])")
        self._spelling = [
            (re.compile(item["pattern"]), item["replacement"]) for item in spelling
        ]
        self._pet = re.compile(r"(?<![a-z0-9])pet(?![a-z0-9])")
        self._aids = re.compile(r"(?<!hearing )(?<![a-z0-9])aids(?![a-z0-9])")

    def normalize(self, text: str, *, expand_abbrev: bool = True, context: str = "") -> str:
        if not text:
            return ""
        text = fold_accents(text)
        text = (
            text.replace("’", "'")
            .replace("‘", "'")
            .replace("–", "-")
            .replace("—", "-")
            .replace("×", "x")
        )
        if expand_abbrev:
            text = self._upper_right.sub(lambda m: m.group(0) + " right", text)
            text = self._upper_left.sub(lambda m: m.group(0) + " left", text)
            for pattern, expansion in self._upper:
                text = pattern.sub(lambda m, exp=expansion: m.group(0) + " " + exp, text)
        text = text.lower().replace("'", "")
        if expand_abbrev:
            for pattern, expansion in self._phrases:
                text = pattern.sub(lambda m, exp=expansion: m.group(0) + " " + exp, text)
            for pattern, expansion in self._any:
                text = pattern.sub(lambda m, exp=expansion: m.group(0) + " " + exp, text)
            text = self._expand_context(text, context)
        for pattern, replacement in self._spelling:
            text = pattern.sub(replacement, text)
        text = re.sub(r"[^a-z0-9]+", " ", text)
        return re.sub(r"\s+", " ", text).strip()

    def _expand_context(self, text: str, context: str) -> str:
        # PET is pre-eclampsia in obstetric notes and a scan name elsewhere.
        blob = f"{text}\n{(context or '').lower()}"
        if self._pet.search(text) and _pregnancy_context(blob):
            text = self._pet.sub("pet pre-eclampsia", text)
        text = self._aids.sub("aids acquired immunodeficiency syndrome", text)
        return text

    def tokens(self, normalized: str) -> list[str]:
        out = []
        for token in normalized.split():
            if token in STOP:
                continue
            if token.isdigit() and len(token) > 2:
                continue
            out.append(token)
        return out


@lru_cache(maxsize=1)
def get_normalizer() -> Normalizer:
    return Normalizer()
