"""Parent and child links inferred from MMS codes.

Truncating the last character of the suffix lands on another catalogue code
for every dotted code in the 2026-01 file. Depth-1 codes have no parent here.
"""

from __future__ import annotations

from collections import defaultdict

from coder.catalogue import Category


def parent_code(code: str) -> str | None:
    if "." not in code:
        return None
    stem, suffix = code.split(".", 1)
    if len(suffix) <= 1:
        return stem
    return f"{stem}.{suffix[:-1]}"


class Hierarchy:
    def __init__(self, categories: list[Category]) -> None:
        self.by_code = {item.code: item for item in categories}
        self.children: dict[str, list[str]] = defaultdict(list)
        for item in categories:
            parent = parent_code(item.code)
            if parent and parent in self.by_code:
                self.children[parent].append(item.code)
        for kids in self.children.values():
            kids.sort()

    def parent(self, code: str) -> str | None:
        parent = parent_code(code)
        if parent and parent in self.by_code:
            return parent
        return None

    def siblings(self, code: str) -> list[str]:
        parent = self.parent(code)
        if not parent:
            return []
        return [child for child in self.children.get(parent, []) if child != code]

    def ancestors(self, code: str) -> list[str]:
        out = []
        current = self.parent(code)
        while current:
            out.append(current)
            current = self.parent(current)
        return out
