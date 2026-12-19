"""Load the supplied ICD-11 MMS catalogue. The file is never rewritten."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from coder.paths import MMS_PATH


@dataclass(frozen=True)
class Category:
    code: str
    title: str
    chapter: str
    leaf: bool
    residual: bool
    depth: int
    uri: str


def load_catalogue(path: Path | None = None) -> list[Category]:
    source = path or MMS_PATH
    with source.open(encoding="utf-8") as handle:
        rows = json.load(handle)
    categories = [
        Category(
            code=row["code"],
            title=row["title"],
            chapter=str(row["chapter"]),
            leaf=bool(row["leaf"]),
            residual=bool(row["residual"]),
            depth=int(row["depth"]),
            uri=row["uri"],
        )
        for row in rows
    ]
    codes = [item.code for item in categories]
    if len(codes) != len(set(codes)):
        raise ValueError(f"duplicate codes in {source}")
    return categories
