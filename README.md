# UK group → business units

Splits large UK groups into business units from their Companies House group accounts,
classifies each unit on five dimensions, and stores the result with page-level evidence.

**What runs where.** Everything runs in Docker (the pipeline, OCR, the layout reader, Postgres) except the
AI models: a local [Ollama](https://ollama.com/download) server on the host serves them, because Docker on a
Mac cannot use its GPU. **You need:** Docker, Ollama with the three models (`make models`, ~43 GB), a GPU with
~24 GB of memory (Apple Silicon or NVIDIA; CPU-only works but is slow), and a free Companies House API key.
`make run` checks all of this first and stops with what is missing. The results are already in `results/`,
so they can be reviewed without a run.

## Deliverables (as listed in the brief)

| Brief | Where |
|---|---|
| 1. Code, with one command for all 25 groups | this repo; **`make run`** (below) |
| 2. Results: one record per business unit, all 25 groups | `results/units.csv`, `results/units.json` |
| 3. Schema: SQL, and how it links to the companies table and the vector database | `sql/schema.sql` (the linking note is its header) |
| 4. Design note (2 pages) | `docs/DESIGN_NOTE.md` (printable: `docs/DESIGN_NOTE.pdf`) |
| Step 6: the written scale plan | `docs/DESIGN_NOTE.md`, §4 |

Each results record holds what the brief asks for, and nothing else:

| Brief | Columns (`results/units.csv`; the same fields nested in `results/units.json`) |
|---|---|
| The group and its company number | `group_name`, `company_number` |
| Top UK parent: confirmed, or flagged and why | `top_uk_parent` (confirmed / changed / review), `top_uk_parent_reason` |
| Format of the accounts | `latest_accounts_format`, `prior_accounts_format` (with each one's made-up date) |
| The unit: name, short description, basis | `unit_name`, `unit_description`, `unit_basis` |
| Geography-only groups flagged | `geography_only` (yes / no) |
| The source: filing, page and a short quote | `source_filing` (latest / prior: the accounts above), `source_page`, `source_quote` |
| The 5 dimensions, each with the text it is based on | `offering`, `business_model`, `problem_solved`, `use_case`, `customers`, each with `_page` and `_quote` |
| Change versus the prior year | `change_vs_prior` (e.g. "renamed (last year: Nutrition)"), with `change_filing`, `change_page`, `change_quote` |
| No units found: one record saying why | `no_units_reason` |

Quotes are cut to 240 characters in the CSV; the JSON has them in full. The pipeline's review flags (e.g. a second
opinion disagrees, a change the filing does not explain) are kept in the database (`bu.group_result.flags`,
`bu.unit_change.flags`), not in the results file.

**Formats.** Companies House served every filing used for these 25 groups as an image-only PDF (no text layer, no
iXBRL offered), so each is recorded as `scanned_pdf` and read by OCR. The iXBRL and text-PDF readers are used
whenever a filing offers them and are covered by tests (`tests/test_ixbrl.py`, `tests/test_text_pdf.py`).

## Setup

1. Get a free Companies House REST API key (developer.company-information.service.gov.uk).
2. `cp .env.example .env` and put the key in it (`.env` is git-ignored): `CH_API_KEY=...`
3. `make build`
4. Install [Ollama](https://ollama.com/download) on the host and start it, then run **`make models`**. It
   shows what it will download and asks first. It picks the build for the machine: MLX builds on Apple
   Silicon, standard builds on NVIDIA, AMD or CPU-only machines. The app uses whichever build Ollama has.

   | Model (Apple Silicon / other) | Download | Used for |
   |---|---|---|
   | `qwen3.8:27b-mlx` / `qwen3.8:27b` | 18.2 / 17.7 GB | step E: reads the filing and answers |
   | `qwen3.6:35b-mlx` / `qwen3.6:35b` | 23.1 / 22.6 GB | step B: checks each candidate page, re-reads the few hard pages; step C: reads the key pages and names the units; step E: checks each answer |
   | `bge-m3:latest` | 1.2 GB | step B: ranks pages by meaning; step E: ranks the sentence fallback |

   Each large model needs about 20-25 GB of free memory, and they are loaded one at a time. Without a GPU
   (Apple, NVIDIA or AMD) they run, but slowly. `make preflight` (the first thing `make run` does) checks the
   key and the models and stops if one is missing. `make run ALLOW_RULES_FALLBACK=1` runs without the
   models on purpose: steps B, C and E then use the hand-written rules (much less accurate) and say so.
   `LLM_MODEL`, `CHECK_MODEL` and `VLM_MODEL` name one build exactly.

   Model answers are cached under the build's name. A different build (for example the standard one
   instead of MLX) answers afresh, and its answers may differ slightly from the shipped results, which
   were made with the MLX builds.

## Run

**`make run`** runs everything on all 25 groups and writes `results/units.json` and `results/units.csv`.

- Each step skips work already done (downloads, OCR, second readings, model answers), so a re-run is fast.
- The first run takes about 25 minutes of OCR on 14 cores.
- `SPLIT=development` (or `held_out`), or `ONLY="1 6"`, limits a run to some groups.
- `LAYOUT=0` skips the second reading. Docling reads the 169 planned pages of the 15 groups in the `development` split in
  about 3.5 minutes (CPU), then the vision model re-reads the 19 where Docling's reading was not trusted or
  the OCR was unsure, in about 3.5 minutes more (on Apple Silicon).
  The first `make layout` builds the Docling image (3.9 GB).
- `VLM_ESCALATE=off` skips the vision re-reads. `LAYOUT_ENGINE=vlm` has the vision model read every planned
  page instead (about 30 minutes; `data/layout_vlm/`; set it for every step, as later steps read that folder).

Numbers are the brief's steps; letters (B–G) are the names the code and its messages use.

| Step | Command | Output |
|---|---|---|
| Recon: filings, top-UK-parent check | `make recon` | `data/recon/recon.json` |
| 1. Fetch latest and prior group accounts; record format | `make fetch` | `data/raw/`, `data/manifest.json` |
| 2. Read: iXBRL, text layer, or OCR | `make read` | `data/text/` (page text with OCR word boxes) |
| 3 (B). Find the key pages; plan their second reading | `make locate` | `data/locate.json` |
| 3 (B). Second reading of the planned pages: Docling, then the vision model on the hard ones | `make layout` | `data/layout/` |
| 3 (C). Extract units: a model reads the key pages under the written unit rules, code checks every unit | `make extract` | `data/extract.json` |
| 3 (D). Compare with the prior year | `make compare` | `data/changes.json` |
| 4 (E). Enrich: the 5 dimensions, cited | `make enrich` | `data/enrich.json` |
| 5 (F). Store in Postgres (new run; history kept); tables in `sql/schema.sql` | `make store` | database `bu`, `data/vector_payload.jsonl` |
| Results file (G) | `make results` | `results/units.json`, `results/units.csv` |
| Audit: every quote in the results file looked up in the filing text it cites | `make audit` | printed: made up = 0 |

## Measured accuracy

The results file covers the brief's 25 groups. Accuracy is measured on 75 more UK groups the pipeline was not
built on, in three batches of 25: each group the counterpart of a brief group (same kind of business, ownership,
reporting style), picked from names and filing lists before any accounts were read. Each batch was scored once,
blind, then used for development; the table is the last batch. Answer key drafted from page images, blind to
the pipeline; key and code sealed by fingerprint; one run, scored once. The extra groups' files and keys are not
in this repo (it holds the brief's deliverables); they are available on request.

| Model reading the units (same pages, same checks) | Groups all right: latest year | Prior year | Changes since last year | Fee per group |
|---|---|---|---|---|
| **qwen3.6, local (delivered)** | **18/25 = 72% (95% CI 52–86)**; units found 82%, right among listed 85% | 17/25 | 15/25 | none |
| Claude Sonnet 5.5 | 17/25 = 68% | 18/25 | 17/25 | $0.14 |
| Claude Opus 5.5 | 19/25 = 76% | 18/25 | 17/25 | $0.33 |

A second local model, Qwen 4, scored within 1–2 groups of ours (latest 17/25, prior 18/25, changes 17/25).

After the blind test, two general checks were added (more region forms; revenue types as one business,
including new / used vehicles): 62 → 63 of the 75 development groups (the brief's 25 + the first two batches);
19/25 on the blind sample, which is no longer blind.
Details and what does not work yet: `docs/DESIGN_NOTE.md`.


**Nothing made up, checkable in one command.** `make audit` (the last step of `make run`) looks up every quote
in `results/units.json` on its page of the filing it cites, in the text the pipeline stored, and checks that
each unit's name is in its own quote. Current results: 89 unit, 203 dimension and 87 change quotes, all found;
86 unit names in their quote, 3 named after the group (rule 4: a group's only unit, when it is a single business or
reports by region only). Made up: 0.

Scoring against the hand-made answer key (`eval/answer_key.json`):
`make score-locate`, `make score-extract`, `make score-compare`, `make score-enrich`, `make check-key`.
Tests and lint: `make test`, `make lint` (the database tests run when `make db` is up).

## Layout

```
src/ukunits/
  settings.py          paths, limits, model and database settings
  domain/              pydantic models: documents, evidence, units, changes
  companies_house/     Companies House: client, rate limit, filing selection, ownership walk
  documents/           untrusted files: security, formats, OCR, text layer, iXBRL, second readers (VLM, Docling)
  evidence/            numbered lines, sentences, resolver (citation -> exact quote), fuzzy quote check
  locate/              step B: search.py = pages by meaning + keywords + a model's page check; the rules locator;
                       second-reading plan
  extract/             unit extractor contract, registry, finalise; model.py = the model extractor,
                       checks.py + places.py = code checks on its units; rules/ = the rules extractor (second opinion)
  compare/             step D: prior-year changes, explained from the filing
  enrich/              step E: cues as data, page finding, LLM sentence selector
  llm/                 minimal Ollama client (labels only, cached)
  store/               step F: Postgres loader
  pipeline/            one module per step; orchestration only
  evaluation/          scoring against the answer key
  cli.py               wires the steps to the command line
sql/schema.sql         step F tables and views; its header: how they link to your data
docs/DESIGN_NOTE.md    the two-page design note, with the scale plan (§4); DESIGN_NOTE.pdf: the same, printable
config/                the 25 groups and the development / held-out split
eval/                  the written unit rules and the brief groups' answer key (used by the tests and `make score-*`)
results/               the results file
```

## Evidence rule

Extractors never write quotes. They cite numbered lines (`p136.L5`); `evidence.resolver`
cuts the quote from our stored page text at those lines' exact offsets and fingerprints the
page. Citations that point at nothing are dropped and flagged; a unit with no valid citation
is rejected. Every extractor is held to the same rule.

