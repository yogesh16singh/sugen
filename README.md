# ICD-11 coder

Offline development score from `public/score.py`: **75.0 / 75** (top-1 1.000, top-3 1.000, 60 notes, no API key). The same run peaked at 132 MB and finished in 1.9 s. That is the ceiling of the 75-point slice, not a hidden score.

Hidden estimate: the same-clinic slice should fall below that ceiling, because several phrases were added while reading development misses. I would put it around **62–70 of 75**. The 25-point slice adds chapters and languages these 60 notes do not cover. Latin-script aliases help some Spanish, French, and Swahili wording; a German sentence in the separate file matched no title. I would put that slice around **8–14 of 25**. Together that is roughly **70–84 / 100**, and a result in the mid-60s would not surprise me.

Added data: no WHO inclusion, exclusion, or index file. Requests to the ICD CDN and the WHO browser were blocked before a response. Runtime uses `public/data/mms-2026-01.json` plus `knowledge/abbreviations.json`, `spelling.json`, and `synonyms.json`. Parents are truncated codes that already exist in the catalogue. Nothing is fetched at runtime. See `knowledge/SOURCES.md`.

Beyond the 60 notes: `eval/synthetic_notes.jsonl` has 32 notes I wrote and labeled from the MMS title (other chapters, negation, family history, abbreviations, Spanish, French, Swahili, German). Offline top-1 was 31/32. The miss is the German note. Those labels are not clinician-reviewed, and 31/32 is not an estimate of the hidden set. Many of those notes use the title's own words.

AI tooling mistake: the first retrieval path discarded an assessment of one word and searched the whole note instead. "Gastritis" then ranked Helicobacter pylori gastritis even though the antigen was negative (`dev-021` in `experiments/baseline/failures.jsonl`). The ranker keeps the one-word assessment. That note is now correct, and the baseline number 27.1 was left as measured.

Run from the repo root, with the notes at `./in/notes.jsonl`:

```
docker compose run coder /in/notes.jsonl /out/predictions.jsonl
```

Predictions are written to `./out/predictions.jsonl` as each note finishes. With no key, every note is ranked locally. `OPENAI_API_KEY` or `ANTHROPIC_API_KEY` is used only when no title is fully supported, through `HTTPS_PROXY`, with a ceiling of 0.80 USD. Checked in this session. `docker compose build` produced `icd11-coder:local`. From a fresh clone of `e50d31d`, `docker compose run coder /in/notes.jsonl /out/predictions.jsonl` with no API keys wrote 60 predictions in 1.7 s. `score.py` on that file: 75.0 / 75, no missing ids, no invalid codes, no duplicate ids, at most three codes. The same image with Docker's network disabled, a fake OpenAI key, and a dead proxy still scored 75.0 / 75. The one note with no title match reported `APIConnectionError` twice and still received catalogue codes. Host peak RSS for the 60 notes was 132 MB.

Time spent: 1 day.
