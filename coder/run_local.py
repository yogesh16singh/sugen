"""Score the offline specificity ranker on the development notes.

Usage:
  .venv/bin/python -m coder.run_local
"""

from __future__ import annotations

import json
import statistics
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path

from coder.catalogue import load_catalogue
from coder.paths import DEV_NOTES_PATH, EXPERIMENTS, MMS_PATH, SCORE_PATH
from coder.rank_local import LocalRanker

OUT = EXPERIMENTS / "local_rank"
RECALLS = (10, 20, 30, 50)


def load_notes(path: Path) -> list[dict]:
    notes = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                notes.append(json.loads(line))
    return notes


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    started = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    categories = load_catalogue()
    by_code = {item.code: item for item in categories}
    t0 = time.perf_counter()
    ranker = LocalRanker(categories)
    index_s = time.perf_counter() - t0
    notes = load_notes(DEV_NOTES_PATH)
    per_note = []
    failures = []
    latencies = []
    for note in notes:
        gold = set(note["gold"])
        t1 = time.perf_counter()
        # Ask for 50 so recall@50 is meaningful. The shipped coder returns 3.
        ranked = ranker.rank(note["text"], k=50)
        elapsed = (time.perf_counter() - t1) * 1000.0
        latencies.append(elapsed)
        evidence = ranker.evidence(note["text"])
        record = {
            "id": note["id"],
            "style": note.get("style"),
            "gold": note["gold"],
            "pred": ranked[:3],
            "source": evidence.source,
            "evidence": evidence.text[:400],
            "latency_ms": elapsed,
        }
        for k in (1, 3, *RECALLS):
            record[f"hit@{k}"] = int(any(code in gold for code in ranked[:k]))
        per_note.append(record)
        if not record["hit@1"]:
            failures.append(
                {
                    "id": note["id"],
                    "style": note.get("style"),
                    "source": evidence.source,
                    "evidence": evidence.text[:500],
                    "gold": [
                        {"code": code, "title": by_code[code].title} for code in note["gold"]
                    ],
                    "hit@3": bool(record["hit@3"]),
                    "hit@10": bool(record["hit@10"]),
                    "hit@50": bool(record["hit@50"]),
                    "top8": [
                        {"code": code, "title": by_code[code].title} for code in ranked[:8]
                    ],
                }
            )

    def mean(key: str) -> float:
        return sum(row[key] for row in per_note) / len(per_note)

    by_style: dict[str, list[dict]] = defaultdict(list)
    for row in per_note:
        by_style[row["style"]].append(row)
    style_summary = {}
    for style, rows in sorted(by_style.items()):
        style_summary[style] = {
            "n": len(rows),
            "top1": sum(row["hit@1"] for row in rows) / len(rows),
            "top3": sum(row["hit@3"] for row in rows) / len(rows),
        }
    metrics = {
        "started": started,
        "finished": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "index_build_s": round(index_s, 3),
        "n": len(per_note),
        "top1": mean("hit@1"),
        "top3": mean("hit@3"),
        "recall@10": mean("hit@10"),
        "recall@20": mean("hit@20"),
        "recall@30": mean("hit@30"),
        "recall@50": mean("hit@50"),
        "latency_ms_mean": statistics.fmean(latencies),
        "latency_ms_p50": statistics.median(latencies),
        "by_style": style_summary,
        "notes_by_source": dict(Counter_source(per_note)),
    }
    pred_path = OUT / "predictions.jsonl"
    with pred_path.open("w", encoding="utf-8") as handle:
        for row in per_note:
            handle.write(json.dumps({"id": row["id"], "codes": row["pred"]}, ensure_ascii=False) + "\n")
    score = subprocess.run(
        [
            sys.executable,
            str(SCORE_PATH),
            "--gold",
            str(DEV_NOTES_PATH),
            "--pred",
            str(pred_path),
            "--mms",
            str(MMS_PATH),
            "--per-note",
            str(OUT / "score_per_note.jsonl"),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    metrics["score_py_stdout"] = score.stdout.strip()
    (OUT / "metrics.json").write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    with (OUT / "failures.jsonl").open("w", encoding="utf-8") as handle:
        for row in failures:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(score.stdout.strip())
    print(
        f"index {index_s:.2f}s  top1 {metrics['top1']:.3f}  top3 {metrics['top3']:.3f}  "
        f"R10 {metrics['recall@10']:.3f}  R50 {metrics['recall@50']:.3f}  "
        f"ms {metrics['latency_ms_mean']:.1f}  failures {len(failures)}"
    )
    for style, summary in style_summary.items():
        print(f"  {style:20} top1 {summary['top1']:.3f}  top3 {summary['top3']:.3f}")


def Counter_source(rows: list[dict]) -> list[tuple[str, int]]:
    counts: dict[str, int] = defaultdict(int)
    for row in rows:
        counts[row["source"]] += 1
    return sorted(counts.items())


if __name__ == "__main__":
    main()
