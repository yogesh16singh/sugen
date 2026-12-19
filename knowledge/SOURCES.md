# Terminology sources

Runtime reads only files in this repository. It does not call the WHO API.

## Supplied catalogue

- File: `public/data/mms-2026-01.json`
- Release: ICD-11 MMS 2026-01, as shipped with the assignment
- Fields used: code, title, chapter, leaf, residual, depth, uri
- Licence: the file is part of the assignment pack. No extra WHO extract was merged into it.

## Added locally

- `knowledge/abbreviations.json`, `knowledge/spelling.json`, `knowledge/synonyms.json`
- Written for this project from the wording of the supplied titles and from ordinary clinical abbreviations. They are not a WHO download.
- Synonyms are appended to the query. They do not add codes that are absent from the supplied catalogue.

## WHO enrichment that was not obtained

On 2026-12-19 an outbound request to these URLs was blocked before any HTTP status came back:

- `https://icdcdn.who.int/static/releasefiles/2025-01/SimpleTabulation-ICD-11-MMS-en.txt`
- `https://icd.who.int/browse/2025-01/mms/en`
- `https://platform.openai.com/docs/pricing`

No inclusion terms, exclusion terms, definitions, index, or multilingual WHO release file is in the image. Parent links are inferred by truncating the supplied code, which lands on another supplied code for every dotted code. That is not an official parent file.
