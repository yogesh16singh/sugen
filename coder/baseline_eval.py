"""Measure the lexical baseline on the development notes.

The scored system was declared before looking at the numbers: reciprocal rank
fusion of BM25, word TF-IDF, and character TF-IDF, queried with the extracted
assessment, or the full note when no assessment is found.

Usage (from the repository root):
  .venv/bin/python -m coder.baseline_eval
"""

from __future__ import annotations

import json
import resource
import statistics
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path

from coder.catalogue import load_catalogue
from coder.paths import DEV_NOTES_PATH, EXPERIMENTS, MMS_PATH, SCORE_PATH
from coder.retrieve import BM25_B, BM25_K1, RRF_K, TitleRetriever
from coder.sections import extract_assessment
from coder.textnorm import get_normalizer

HITS = (1, 3, 10, 20, 30, 50)
RECALLS = (10, 20, 30, 50)
OUT_DIR = EXPERIMENTS / "baseline"
PREDECLARED = "rrf_assessment"


def load_notes(path: Path) -> list[dict]:
    notes = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                notes.append(json.loads(line))
    return notes


def hit_at(ranked: list[str], gold: set[str], k: int) -> int:
    return int(any(code in gold for code in ranked[:k]))


def recall_at(ranked: list[str], gold: set[str], k: int) -> float:
    if not gold:
        return 0.0
    return len(set(ranked[:k]) & gold) / len(gold)


def summarise(rows: list[dict]) -> dict:
    n = len(rows) or 1
    summary = {
        "n": len(rows),
        "top1": sum(row["top1"] for row in rows) / n,
        "top3": sum(row["top3"] for row in rows) / n,
    }
    for k in RECALLS:
        summary[f"recall@{k}"] = sum(row[f"recall@{k}"] for row in rows) / n
        summary[f"hit@{k}"] = sum(row[f"hit@{k}"] for row in rows) / n
    latencies = [row["latency_ms"] for row in rows]
    summary["latency_ms_mean"] = statistics.fmean(latencies) if latencies else 0.0
    summary["latency_ms_p50"] = statistics.median(latencies) if latencies else 0.0
    if len(latencies) >= 2:
        summary["latency_ms_p95"] = statistics.quantiles(latencies, n=20)[18]
    else:
        summary["latency_ms_p95"] = summary["latency_ms_mean"]
    return summary


def official_points(top1: float, top3: float) -> float:
    # Dev notes are all slice A. score.py uses 75 * (2/3 top1 + 1/3 top3).
    return 75.0 * (2.0 / 3.0 * top1 + 1.0 / 3.0 * top3)


def main() -> None:
    started = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    normalizer = get_normalizer()
    categories = load_catalogue()
    by_code = {item.code: item for item in categories}
    t0 = time.perf_counter()
    retriever = TitleRetriever(categories, normalizer)
    index_s = time.perf_counter() - t0

    notes = load_notes(DEV_NOTES_PATH)
    systems = (
        "bm25_full",
        "bm25_assessment",
        "word_tfidf_assessment",
        "char_tfidf_assessment",
        PREDECLARED,
        "rrf_full",
    )
    per_system: dict[str, list[dict]] = {name: [] for name in systems}
    per_note_out = []
    assessments = []
    query_has_gold_terms = 0

    for note in notes:
        gold = set(note["gold"])
        extracted = extract_assessment(note["text"])
        full_norm = normalizer.normalize(note["text"], expand_abbrev=True)
        if extracted.assessment:
            query = normalizer.normalize(
                extracted.assessment,
                expand_abbrev=True,
                context=note["text"],
            )
            query_source = "assessment"
        else:
            query = full_norm
            query_source = "full_note"
        if len(normalizer.tokens(query)) < 2:
            query = full_norm
            query_source = "full_note"

        gold_covered = True
        for code in gold:
            title_norm = normalizer.normalize(by_code[code].title, expand_abbrev=False)
            content = {
                token
                for token in normalizer.tokens(title_norm)
                if token not in {"unspecified", "specified", "other", "site", "organism", "agent"}
            }
            if content and not content <= set(normalizer.tokens(query)):
                gold_covered = False
        if gold_covered:
            query_has_gold_terms += 1

        searches = {
            "bm25_full": lambda: [c for c, _ in retriever.bm25(full_norm, k=50)],
            "bm25_assessment": lambda: [c for c, _ in retriever.bm25(query, k=50)],
            "word_tfidf_assessment": lambda: [c for c, _ in retriever.word_tfidf(query, k=50)],
            "char_tfidf_assessment": lambda: [c for c, _ in retriever.char_tfidf(query, k=50)],
            PREDECLARED: lambda: retriever.fuse(query, k=50),
            "rrf_full": lambda: retriever.fuse(full_norm, k=50),
        }
        ranked_by_system = {}
        for name, fn in searches.items():
            t1 = time.perf_counter()
            ranked = fn()
            elapsed_ms = (time.perf_counter() - t1) * 1000.0
            ranked_by_system[name] = ranked
            row = {
                "id": note["id"],
                "style": note.get("style"),
                "latency_ms": elapsed_ms,
                "top1": hit_at(ranked, gold, 1),
                "top3": hit_at(ranked, gold, 3),
            }
            for k in RECALLS:
                row[f"hit@{k}"] = hit_at(ranked, gold, k)
                row[f"recall@{k}"] = recall_at(ranked, gold, k)
            per_system[name].append(row)

        chosen = ranked_by_system[PREDECLARED]
        record = {
            "id": note["id"],
            "style": note.get("style"),
            "gold": note["gold"],
            "query_source": query_source,
            "pred": chosen[:3],
            "top1": hit_at(chosen, gold, 1),
            "top3": hit_at(chosen, gold, 3),
            "hit@10": hit_at(chosen, gold, 10),
            "hit@20": hit_at(chosen, gold, 20),
            "hit@30": hit_at(chosen, gold, 30),
            "hit@50": hit_at(chosen, gold, 50),
            "latency_ms": per_system[PREDECLARED][-1]["latency_ms"],
        }
        per_note_out.append(record)
        assessments.append(
            {
                "id": note["id"],
                "style": note.get("style"),
                "query_source": query_source,
                "labeled": extracted.labeled,
                "assessment": extracted.assessment,
                "excluded": extracted.excluded,
                "query": query,
                "gold": [
                    {"code": code, "title": by_code[code].title} for code in note["gold"]
                ],
            }
        )

    metrics = {
        "started": started,
        "finished": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "n_notes": len(notes),
        "n_categories": len(categories),
        "index_build_s": round(index_s, 3),
        "rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "predeclared_system": {
            "name": PREDECLARED,
            "description": (
                "RRF of BM25, word TF-IDF (1-2 grams) and character TF-IDF "
                "(3-5 grams) on the extracted assessment; full note if no assessment"
            ),
            "bm25_k1": BM25_K1,
            "bm25_b": BM25_B,
            "rrf_k": RRF_K,
            "fusion_pool": 100,
        },
        "query_contains_all_gold_content_tokens": query_has_gold_terms / len(notes),
        "notes_with_assessment": sum(1 for row in assessments if row["query_source"] == "assessment"),
        "systems": {},
        "by_style": {},
    }
    for name, rows in per_system.items():
        metrics["systems"][name] = summarise(rows)
        metrics["systems"][name]["dev_points_estimate"] = official_points(
            metrics["systems"][name]["top1"],
            metrics["systems"][name]["top3"],
        )

    by_style: dict[str, list[dict]] = defaultdict(list)
    for row in per_system[PREDECLARED]:
        by_style[row["style"] or "unknown"].append(row)
    for style, rows in sorted(by_style.items()):
        metrics["by_style"][style] = summarise(rows)

    pred_path = OUT_DIR / "predictions.jsonl"
    with pred_path.open("w", encoding="utf-8") as handle:
        for row in per_note_out:
            handle.write(json.dumps({"id": row["id"], "codes": row["pred"]}, ensure_ascii=False) + "\n")

    score_log = subprocess.run(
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
            str(OUT_DIR / "score_per_note.jsonl"),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    metrics["score_py_stdout"] = score_log.stdout.strip()

    (OUT_DIR / "metrics.json").write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    with (OUT_DIR / "per_note.jsonl").open("w", encoding="utf-8") as handle:
        for row in per_note_out:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    with (OUT_DIR / "assessments.jsonl").open("w", encoding="utf-8") as handle:
        for row in assessments:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")

    failures = []
    for row, assessment in zip(per_note_out, assessments):
        if row["top1"]:
            continue
        chosen = next(item for item in per_system[PREDECLARED] if item["id"] == row["id"])
        ranked = None
        # Recover the ranked list by searching once more. Deterministic.
        query = assessment["query"]
        ranked = retriever.fuse(query, k=10)
        failures.append(
            {
                "id": row["id"],
                "style": row["style"],
                "gold": assessment["gold"],
                "query_source": row["query_source"],
                "assessment": assessment["assessment"],
                "excluded": assessment["excluded"],
                "query": query,
                "top1": bool(row["top1"]),
                "top3": bool(row["top3"]),
                "hit@10": bool(row["hit@10"]),
                "hit@50": bool(row["hit@50"]),
                "top10": [
                    {"code": code, "title": by_code[code].title} for code in ranked
                ],
                "latency_ms": chosen["latency_ms"],
            }
        )
    with (OUT_DIR / "failures.jsonl").open("w", encoding="utf-8") as handle:
        for row in failures:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")

    print(metrics["score_py_stdout"])
    print(f"index_build_s {index_s:.2f}  assessment_queries {metrics['notes_with_assessment']}/{len(notes)}")
    print(f"query covers gold content tokens {metrics['query_contains_all_gold_content_tokens']:.3f}")
    for name, summary in metrics["systems"].items():
        print(
            f"{name:24} top1 {summary['top1']:.3f}  top3 {summary['top3']:.3f}  "
            f"R10 {summary['recall@10']:.3f}  R20 {summary['recall@20']:.3f}  "
            f"R30 {summary['recall@30']:.3f}  R50 {summary['recall@50']:.3f}  "
            f"ms {summary['latency_ms_mean']:.1f}"
        )
    for style, summary in metrics["by_style"].items():
        print(
            f"style {style:20} n={summary['n']:2}  top1 {summary['top1']:.3f}  "
            f"top3 {summary['top3']:.3f}  R10 {summary['recall@10']:.3f}"
        )


if __name__ == "__main__":
    main()
