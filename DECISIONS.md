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

## 2026-12-19 21:30 — No WHO extract, no embedding file

Commit: `13c784343b1d6675fbdb4240003496607b5ebf39`

Decision. Ship on the supplied catalogue plus the local abbreviation, spelling, and synonym lists. Do not call the WHO API at runtime.

Options considered. Download the MMS simple tabulation (inclusions, exclusions, index, parents). Call the ICD API during coding. Embed titles with multilingual-e5-small or base and fuse them with BM25.

What happened. Requests to `https://icdcdn.who.int/static/releasefiles/2025-01/SimpleTabulation-ICD-11-MMS-en.txt`, `https://icd.who.int/browse/2025-01/mms/en`, and the OpenAI pricing page were blocked before any HTTP status returned. No inclusion file and no embedding weights were saved. Details are in `knowledge/SOURCES.md`. Parent links are the supplied code with the last suffix character removed. That parent is itself in the catalogue for every dotted code, which is what `coder/hierarchy.py` uses.

Why. A runtime WHO call would fail in the grading network, which allows only the model APIs through `HTTPS_PROXY`. An unmeasured embedding would be a guess. On these 60 notes the title ranker already has recall 1.0 at three codes, so an embedding would earn its place on notes that do not complete-match a title.

Revisit. If a 2026-01 simple tabulation can be fetched, prefer its inclusions over the hand list. If e5-small can be fetched, measure recall and latency on notes the ranker does not ground, and only then put it in the image.

## 2026-12-19 21:30 — Score every title; depth only breaks a tie

Commit: `13c784343b1d6675fbdb4240003496607b5ebf39`

Decision. Rank by comparing the note with all 18,375 titles. Do not retrieve a shortlist and then walk to children. Do not ban non-leaf codes. Do not add a global bonus for `.Z`. When two codes cover the same number of title words, the deeper catalogue code wins. A selected code suppresses its own ancestors.

Options considered. Expand the top retrieval hits to parents, children, and siblings. Always take the deepest child. Always take the unspecified residual.

What was measured. Baseline reciprocal-rank fusion recall@50 was 0.825, so a shortlist would have hidden some gold codes before any hierarchy rule ran. Scoring every title takes about 13 ms and, on the development notes, recall at 3 and at 50 is 1.0 (`experiments/local_rank/metrics.json`). The earlier global `.Z` bonus had ranked "Diseases of the immune system, unspecified" above Graves disease. Removing it was part of reaching 75.0.

Why. The gold code is the most specific one the note supports. Depth is the right tie-break only after the words match. A deeper code whose extra words are absent stays ineligible.

Revisit. Official parent metadata, if it ever arrives, should replace truncation where the two disagree.

## 2026-12-19 21:30 — "Without" is a bonus, not a required word

Commit: `13c784343b1d6675fbdb4240003496607b5ebf39`

Decision. Delete the object of "no" or "without" from the positive evidence, and keep a one-phrase `absent-...` token. A title that says the same "without" phrase gets a bonus when the note says it. The phrase is not required, so a note that never mentions coma can still match "without coma". "Without complication" stays the uncomplicated flag.

Options considered. Leave negated words in the evidence. Require the without-phrase as a mandatory title word.

What was measured. Leaving "aura" in the evidence ranked "migraine with aura" first for a note that said without aura. Requiring the without-token dropped the development score from 75.0 to 73.7: `dev-044` is hypoglycaemia without coma, and the note never says coma, so that code became ineligible and type 2 diabetes ranked first. The bonus version was re-scored with `score.py` at 75.0 / 75. On the separate notes, "migraine without aura", "sickle cell disease without crisis", and "sepsis without septic shock" then ranked in the right family.

Why. Both failures are the same mistake in opposite directions: a negated word is not support for the positive code, and a without-phrase the note does not repeat is not a reason to reject the residual.

Revisit. Multi-word without-phrases that are slightly paraphrased ("no peritonitis" versus the long appendicitis title) still depend on the leftover disease words plus depth.

## 2026-12-19 21:30 — Model calls only when no title is fully supported

Commit: `13c784343b1d6675fbdb4240003496607b5ebf39`

Decision. If any title is fully supported, return that local order and do not call a model. If none is, fuse BM25 over the assessment queries and, when a key is set, ask OpenAI (`gpt-4o-mini`) or else Anthropic (`claude-3-5-haiku-latest`) to pick from those candidates. The note is a JSON field. Codes outside the candidate list are dropped. Timeout, a bad payload, a missing SDK, or a refused reserve falls back to the local list.

Options considered. Rerank every note. Rerank the 10 development notes whose runner-up is a different stem at the same token count. Rerank nothing.

What was measured. 0 of 60 development notes lack a complete match. 0 pairs share a full sort key. Those 10 different-stem runner-ups were already behind the gold code. With a fake `OPENAI_API_KEY` and a dead proxy, the 60-note run spent 0.00 USD and `score.py` stayed 75.0 / 75. A nonsense note did call the client. With the SDK missing, the attempt raised `ModuleNotFoundError`, was not retried as a second billable call, and still returned catalogue codes. Five threads each reserving 0.40 against a ceiling of 1.00: exactly two reserves succeeded.

Prices were not verified live. `knowledge/pricing.json` uses 1.50 and 6.00 USD per million input and output tokens, ten times the last widely posted gpt-4o-mini list price, and a padded Haiku rate. The ceiling is 0.80 USD, clamped at 0.95. Each call reserves two attempts of 2,500 input and 200 output tokens before it is sent. Official SDKs are used so `HTTPS_PROXY` is their concern. `openai==1.99.9` and `anthropic==0.69.0` resolved from PyPI; installing them into `.venv` then failed because the environment could not write the site-packages directory. The image install was not re-run after that.

Why. On this distribution the local order is already the gold code, including the one-token titles (gout, mumps, tungiasis). Spending the dollar there can only change a correct answer. The dollar is for notes whose words do not cover any title.

Revisit. If a hidden note complete-matches a common English word by accident and the real diagnosis is in another language, this gate will not call the model. That is the case I would reopen first if slice B is weak.

## 2026-12-19 21:30 — Separate notes, labeled by me

Commit: `13c784343b1d6675fbdb4240003496607b5ebf39`

Decision. Keep an extra 32 notes in `eval/synthetic_notes.jsonl`, outside the development file and outside the index. I assigned the gold codes by reading the MMS title. They are not clinician-adjudicated and they are not a hidden-set result.

What was measured. Offline engine, top-1 31/32, top-3 31/32 (`experiments/synthetic/metrics.json`). The miss is a German pneumonia sentence with no synonym and no shared title word. The character fallback still emitted valid codes (`QA00.Z` first), and they are the wrong codes. Chapters in the file that are scarce or absent in the development gold include 02, 03, 06, 07, 08, 09, 10, 17, 19, 20, 22, and 25. Spanish "neumonia", French "paludisme", and Swahili "kipindupindu" hit because those aliases were already in the synonym list before this file existed. I did not add a synonym after seeing the German miss.

Why. The development gold covers 11 chapters and is English. A perfect score there does not measure the other 25 points. Writing the notes with the title's own words makes this an easy test. I am treating 31/32 as a regression check, not as an estimate.

Revisit. Notes paraphrased away from the title, and scripts this synonym list does not cover, are the useful next set. Do not paste them into `knowledge/synonyms.json` just to turn this file green.

## 2026-12-19 21:35 — The image, a fresh clone, and no network

Commit verified: `e50d31dcd1110796f1ed4f8365be11303a2168d6`

Decision. Grade the container, not the virtualenv. The command is the one in the brief, with notes at `./in/notes.jsonl` and predictions at `./out/predictions.jsonl`.

What was measured. `docker compose build` completed and tagged `icd11-coder:local`. A fresh clone of `e50d31d` ran `docker compose run coder /in/notes.jsonl /out/predictions.jsonl` with no API keys: 60 predictions in 1.7 s, `score.py` 75.0 / 75, missing 0, invalid 0, duplicate ids 0, no note over three codes. The same image under `docker run --network none`, with a fake `OPENAI_API_KEY` and `HTTPS_PROXY=http://127.0.0.1:9`, scored 75.0 / 75 on the 60 notes. An extra note with no title words called the client, got `APIConnectionError` on both attempts, spent 0.00 USD, exited 0, and still wrote catalogue codes. `docker compose run` on this Compose version has no `--network` flag, so the disabled-network check used `docker run`. Host peak RSS for the 60-note process was 132 MB.

Why. The grading box has no GPU, a 60-minute cap, and no network except the model APIs. A path that only works in the virtualenv is not the submission.

Revisit. Compose on the grader may accept a network mode in the file. Leaving the service on the default bridge is what lets a real key reach the proxy. Do not set `network_mode: none` in the submitted file.

## 2026-12-19 21:35 — Do not split "E. coli", and do not expand a one-word assessment away

Commit: `994eb5398520cd7a60c3aba9eda13ea3d19ca22b` for the sentence fix. The one-word bug is in the baseline commit `7a2f47e935b95483f0d5b03ce7fd809f7bd2602d` and was removed by `994eb53`.

Decision. A single capital letter before a period is not a sentence boundary. An assessment of one word is the query.

What was measured. In `experiments/baseline/failures.jsonl`, `dev-037` extracted "UTI due to E" because the splitter cut "E. coli", and the gold `GC08.0` was not in the top three. `dev-021` extracted "Gastritis" and then replaced it with the whole note because the query had one token; the first hit was Helicobacter pylori gastritis after a negative antigen. Both notes are top-1 hits in the later 75.0 run.

Why. Those were defects in the reader, found by reading the failure file, not by sweeping weights.

Revisit. Other dotted abbreviations ("Dr.", "q.d.s.") can still split a sentence. Worth a look if a hidden note is cut that way.
