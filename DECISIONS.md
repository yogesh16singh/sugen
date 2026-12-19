# Decision log

Times are Asia/Kolkata. Measurements are from the development notes only. The hidden set has not been seen.

## 2026-12-19 20:52 — Lexical baseline, fixed defaults, no tuning

Commit: `7a2f47e935b95483f0d5b03ce7fd809f7bd2602d`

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

## 2026-12-19 21:16 — Complete title match, then the deeper code

Commit: `994eb5398520cd7a60c3aba9eda13ea3d19ca22b`

Decision. A code is eligible only when every informative word in its title is supported by the assessment. Among eligible codes, more matched words win, then fewer unsupported qualifiers, then a leaf, then greater catalogue depth, then the sum of title-word idf. `.Z` is not given a global bonus. A parent is skipped when a selected code is its descendant.

Options considered. Keep reciprocal-rank fusion and tune its weights. Always walk to the deepest child. Always prefer `.Z`. Score every title for complete support and let depth break ties only after coverage.

What was measured. On the uncommitted ranker, before the guards below, `score.py` printed 68.8 / 75 (top-1 0.900, top-3 0.950, 6 misses). Those six were broad residuals that matched through a broken `or` (`acute or subacute` matched every acute note), a plural fold of `nodes` onto `node`, or an equal word count where idf preferred the shallower block (`CA0Z` over `CA07.0`). After requiring both sides of an `or` to contain a content word, refusing plural stems shorter than the `nodes`/`node` case, adding obstetric and antenatal-supervision terms, and placing depth ahead of idf, one miss remained: `knee` no longer matched `knees`. Restoring singular-to-plural matching, and re-scoring the committed code, official `score.py` reported 75.0 / 75. `experiments/local_rank/metrics.json`: top-1 1.000, top-3 1.000, recall@10 through recall@50 1.000, mean 13.0 ms/note, index 0.48 s, every style 1.000, zero failures. The two-token fallback is gone; one-word assessments stay.

Why. The baseline failures were parents and residuals sitting on the same words as the right child, plus lay terms absent from titles. A weight sweep on 60 notes would not fix either. Depth is only a tie-break after the note has supported the same number of title words, so a deeper code is not chosen when the note lacks its extra words.

Revisit. 75 / 75 is the development ceiling, not a hidden-set estimate. These 60 notes cover 11 chapters and are English. Do not tune further on them. Replace hand synonyms with WHO inclusions if a 2026-01 file can be obtained. Measure embeddings on notes this ranker cannot complete-match, which is where a non-English hidden note will land.
