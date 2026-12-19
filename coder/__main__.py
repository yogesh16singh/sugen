"""Read notes, write one prediction line at a time.

Usage:
  python -m coder /in/notes.jsonl /out/predictions.jsonl
"""

from __future__ import annotations

import json
import os
import sys
import time


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 2:
        print(
            "usage: python -m coder /in/notes.jsonl /out/predictions.jsonl",
            file=sys.stderr,
        )
        return 2
    in_path, out_path = args
    from coder.engine import Engine

    started = time.perf_counter()
    engine = Engine()
    mode = engine.llm.provider or "offline"
    print(
        f"coder ready in {time.perf_counter() - started:.1f}s mode={mode} {engine.llm.budget.snapshot}",
        file=sys.stderr,
    )
    seen: set[str] = set()
    written = 0
    with open(in_path, encoding="utf-8") as source, open(out_path, "w", encoding="utf-8") as dest:
        for lineno, line in enumerate(source, start=1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                print(f"line {lineno}: not JSON ({exc})", file=sys.stderr)
                continue
            note_id = row.get("id") if isinstance(row, dict) else None
            if not isinstance(note_id, str) or not note_id:
                print(f"line {lineno}: missing id", file=sys.stderr)
                continue
            if note_id in seen:
                print(f"duplicate id {note_id}; keeping the first prediction", file=sys.stderr)
                continue
            seen.add(note_id)
            text = row.get("text", "")
            if not isinstance(text, str):
                text = "" if text is None else str(text)
            try:
                codes = engine.predict(text)
            except Exception as exc:
                print(f"{note_id}: {type(exc).__name__}: {exc}", file=sys.stderr)
                codes = []
            dest.write(json.dumps({"id": note_id, "codes": codes[:3]}, ensure_ascii=False) + "\n")
            dest.flush()
            os.fsync(dest.fileno())
            written += 1
            if written % 25 == 0:
                print(
                    f"wrote {written} {engine.llm.budget.snapshot}",
                    file=sys.stderr,
                )
    elapsed = time.perf_counter() - started
    print(
        f"wrote {written} predictions in {elapsed:.1f}s {engine.llm.budget.snapshot}",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
