"""Expand lay, clinical, and multilingual aliases toward ICD-11 wording.

Aliases are matched on already-normalized text, longest first. The original
words stay in place; the ICD-side phrase is appended.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache

from coder.paths import KNOWLEDGE


class SynonymExpander:
    def __init__(self, path=None) -> None:
        raw = json.loads((path or (KNOWLEDGE / "synonyms.json")).read_text(encoding="utf-8"))
        pairs = sorted(raw, key=lambda item: len(item["alias"]), reverse=True)
        self._patterns = [
            (
                re.compile(rf"(?<![a-z0-9]){re.escape(item['alias'])}(?![a-z0-9])"),
                item["add"],
            )
            for item in pairs
        ]

    def expand(self, normalized: str) -> str:
        if not normalized:
            return ""
        text = normalized
        for pattern, addition in self._patterns:
            if pattern.search(text):
                text = pattern.sub(lambda m, extra=addition: m.group(0) + " " + extra, text)
        return re.sub(r"\s+", " ", text).strip()


@lru_cache(maxsize=1)
def get_synonyms() -> SynonymExpander:
    return SynonymExpander()
