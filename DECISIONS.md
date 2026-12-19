# Decision log

Times are Asia/Kolkata. Measurements are from the development notes only. The hidden set has not been seen.

## 2026-12-19 20:52 — Lexical baseline, fixed defaults, no tuning

Commit: `baseline` (hash written in the following entry once `git rev-parse` returned it)

Decision. Retrieve over normalized ICD-11 titles only, with three views fused by reciprocal rank fusion:

- BM25, k1 = 1.2, b = 0.75
- word TF-IDF, unigrams and bigrams, scikit-learn defaults otherwise
- character TF-IDF, word-boundary character 3–5 grams

The query is the extracted assessment (Imp / Dx / A, or a clinician assertion in a transcript). If that query has fewer than two tokens, the full note is used instead. Abbreviations are expanded and American spellings are mapped to the British forms used in ICD-11. No hierarchy rule, no embedding, no external terminology, and no weight was chosen from the development score.

Options considered. Full-note BM25; assessment-only BM25; word TF-IDF; character TF-IDF; the fused assessment query; fused full note.

What was measured, `experiments/baseline/metrics.json`, official `score.py` 27.1 / 75.

| System | Top-1 | Top-3 | Recall@10 | Recall@20 | Recall@30 | Recall@50 | Mean ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| BM25, full note | 0.133 | 0.267 | 0.458 | 0.608 | 0.658 | 0.692 | 1.0 |
| BM25, assessment | 0.283 | 0.433 | 0.575 | 0.708 | 0.758 | 0.808 | 0.2 |
| Word TF-IDF, assessment | 0.250 | 0.450 | 0.608 | 0.708 | 0.742 | 0.792 | 1.4 |
| Character TF-IDF, assessment | 0.250 | 0.450 | 0.592 | 0.692 | 0.775 | 0.792 | 9.8 |
| RRF, assessment (declared system) | 0.300 | 0.483 | 0.625 | 0.725 | 0.758 | 0.825 | 11.4 |
| RRF, full note | 0.117 | 0.283 | 0.458 | 0.642 | 0.675 | 0.758 | 18.4 |

Index build 0.81 s. Peak RSS about 186 MB. Assessment text was used for 54 of 60 notes. By style, the declared system was top-1 0.400 on ambient transcripts (n=15), 0.345 on typed consultations (n=29), and 0.125 on short consultations (n=16). Only 38% of queries contained every content token of the gold title.

Failure file, not a retune. The gold code is often the unspecified or qualified child of a parent that already ranks first (`1F40` above `1F40.Z`, same pattern for tonsillitis, bronchitis, reflux, atrial fibrillation). Lay words that are not in the title miss entirely: thrush, chickenpox, jiggers, bilharzia, tinea capitis, frozen shoulder, Graves, miscarriage, low sugar. `dev-038` keeps "not IBS" inside a longer clause, so irritable bowel syndrome outranks functional constipation. `dev-021` and `dev-008` are one-word assessments ("Gastritis", "jiggers"); the two-token fallback replaced them with the whole note, and the gastritis note then preferred Helicobacter pylori gastritis despite a negative antigen.

Why this, for now. Section extraction is worth keeping: assessment BM25 more than doubles full-note BM25. Fusion adds a small gain over the best single view. The large misses are missing synonyms and specificity, which a weight sweep on 60 notes would hide.

Revisit. Drop the two-token fallback; it is a defect. Add a general synonym layer and a hierarchy rule that picks the most specific supported child, including unspecified when the note does not supply the extra axis. Do that before embeddings or a model call. WHO inclusion terms, if they can be obtained for MMS 2026-01, should replace hand-written synonyms where they cover the same concept.
