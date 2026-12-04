# Design note: splitting UK groups into business units

## 1. Approach

`make run` runs these cached, re-runnable steps per group. **Models read and cite; code checks and decides.**

| Step | What it does | Tools |
|---|---|---|
| 1 Fetch | Latest + prior full-year group accounts (no interims), format recorded; PSC walk flags a higher UK filer | Companies House API |
| 2 Read | Files untrusted (type sniffed, nothing embedded run); iXBRL parsed, text PDFs from text layer, scans OCR'd; page numbers kept; ~11 key pages re-read for layout | Tesseract, Docling, local vision model |
| 3 Find pages | Pages ranked against what UK accounts must disclose (segment note, turnover by class, business description); a model confirms each | bge-m3 + BM25, qwen3.6 |
| 3 Units | Model reads pages as numbered lines under written rules, cites lines; code cuts every quote from our text (none can be invented) and checks each unit: named in its lines, not a region, matches a stated count. Prior year read with latest names → renamed / merged / split / removed / added, with the filing's sentence | qwen3.6 35B + code |
| 4 Enrich | Five dimensions, each a quoted passage checked by a second model; else "not stated in filing" | qwen3.8 27B, qwen3.6 |
| 5 Store | Postgres schema `bu`, beside the companies table; a version per filing and run (history kept); vector payload | Postgres, `sql/schema.sql` |

**Local models by default:** filings stay on the machine, answers are cached and repeatable, no per-call fee.
Hosted models were measured against them (§2).

## 2. Accuracy

**Groups:** the results file covers the brief's 25 only. Accuracy is checked on 75 more UK groups, three batches of
25, each group the counterpart of a brief group (business, ownership, reporting style), picked from filing lists
before any accounts were read. Each batch was scored once, blind, then used for development; the last is below.

**Method:** answer key drafted from page images, blind to the pipeline · key and code sealed by fingerprint · run
once, scored once. Same pages and checks for every model; 57 units in the key (latest year).

| Model | Groups all right: latest year | Prior year | Changes | Units listed | Correct | Missed | Extra | Found | Right among listed | Fee / group |
|---|---|---|---|---|---|---|---|---|---|---|
| **qwen3.6 (ours)** | **18/25 = 72%** (52–86) | 17/25 | 15/25 | 55 | 47 | 10 | 8 | 82% | **85%** | none |
| Claude Sonnet 5.5 | 17/25 = 68% (48–83) | 18/25 | 17/25 | 66 | 51 | 6 | 15 | 89% | 77% | $0.14 |
| Claude Opus 5.5 | 19/25 = 76% (57–89) | 18/25 | 17/25 | 66 | 53 | 4 | 13 | **93%** | 80% | $0.33 |

- All right: every unit right (95% CI). Prior year: same test on last year's accounts. Changes: every change versus
  last year right. Unit columns: latest year; Found = correct ÷ key's units, Right among listed = correct ÷ listed.
- **Made up: 0** in all 100 keyed groups: a unit is kept only if its name is in the lines it cites; code cuts every
  quote from the filing. The 8 extra are real lines judged wrongly: revenue types 3, regions 3, regional segment 1, JV 1.
- Opus is one group ahead on the latest year (right on 3 ours missed, wrong on 2): within chance; ours is 1–2 behind
  on the prior year and changes (ranges overlap). Claude lists more non-units; keys drafted by Claude agents.
- **Decision:** qwen3.6, run locally, by default; a hosted model is worth more as the reviewer (§4). A second local
  model, Qwen 4, scored within 1–2 groups of ours (latest 17/25, prior 18/25, changes 17/25).
- **After the blind test**, two general checks were added (more region forms, e.g. "APAC & EEME"; revenue types as one
  business): development 62 → 63/75; blind sample, no longer blind, 18 → 19/25, right among listed 85% → 92%.

## 3. What failed, and what does not work yet

| Status | Problem | Evidence | Next step |
|---|---|---|---|
| Failed | Hand-written rules | 100% on the groups they were built on, 20% on new groups | Replaced by a model whose every answer code checks |
| Failed | Rewording the model's instructions | Twice, a fix for revenue types broke other groups (Bupa: 3 units → 11) | Fixes go into code checks, each run on all 100 keyed groups |
| Blocked: bot protection | Company websites for the dimensions | 5 of 13 sites allow automated readers (not bypassed); archived copies cut precision 89% → 86% | Read the website text the platform already stores |
| Needs analysts | Judgement calls | Businesses sold in the year (Marshall); sub-brands (TradePoint) | Agree conventions with analysts; add to the rules |
| Open | Changes since last year | 2 of 5 real changes found; 17 reported that are not real, all in the 6 groups whose units were wrong in one of the two years (15 after the post-test unit fixes) | Read last year's units from this year's accounts (the comparative column, same names); use the older filing only to spot reorganisations. Until then, a change with no filing sentence goes to review |
| Blocked: platform data | Dimensions | 44–50% "not stated in filing"; "problem solved" weakest (14 of 75) | The website text in the platform's enrichment table |
| Needs analysts | Answer keys | AI-drafted; 15 of the brief's 25 groups checked by a person | Analysts settle the 11 of 25 groups where models disagree |
| Not attempted (time box) | Stretch goal: subsidiaries → units | Related-undertakings note not parsed | Read the note's table; match each subsidiary's activity to a unit's quoted description; flag unmatched |

## 4. Cost per group and scale plan (10,000+ groups)

**Measured per group** (16 CPU cores, 48 GB memory, integrated GPU): ~6 min (OCR 1.0, pages 2.1, units 0.4,
dimensions 2.6) · model tokens: ~110k in (page check 44k, units 23k, descriptions 42k), ~5k out, ~255k
embedding · ~9 Companies House requests · ~30 MB stored · no API fees.

**10,000 groups, one full pass** (accounts are filed yearly, so ~one pass a year):

| Option | Hardware or service | Time | Cost (estimate) |
|---|---|---|---|
| **Local models, NVIDIA GPUs, LLM serving engine (proposed)** | 4–8 × 80 GB GPUs (~125 GPU-h) + ~600 CPU cores for OCR and layout (~4,700 core-h) | 1–1.5 days | **$450–700 ($0.05–0.07 / group)** |
| Claude Sonnet 5.5 for model steps | API $2 / $10 per M tokens in / out; same CPU work | ~1 day | $3,000–7,000 (Batch API: half) |
| Claude Opus 5.5 for model steps | API $4 / $20 per M tokens | ~1 day | $7,000–16,000 (Batch API: half) |

- A serving engine batches many requests per GPU: 4–8 GPUs replace ~20 one-request-at-a-time workers.
- GPU basis: ~20k tokens/s (35B mixture-of-experts), ~5k/s (27B), 2x margin; $2.5–3.5 per GPU-h, $0.03–0.05
  per core-h; to confirm on a 100-group trial.
- Claude: low end = list prices × our tokens; high end = measured units-step cost scaled up. That step alone,
  measured: Sonnet $0.14, Opus $0.33 per group, for no significant gain (§2).

| Item | Plan |
|---|---|
| Companies House API limit | 600 requests / 5 min per key. ~90,000 requests (~9 per group) at 500 / 5 min → ~15 h. One shared limiter; refused requests wait and retry |
| Refresh | Filing stream (or nightly check: ~10,000 requests, < 2 h) spots a new group-accounts filing → group queued. Only the new filing is read (prior year cached); each run adds a unit version, history kept |
| Failures | Postgres job queue (pending → running → done / failed / review). Steps cached by file fingerprint, so retries resume; 3 retries, then a person. Time limits + watchdog for stuck jobs. Fallbacks (simpler OCR; rules if a model is down) always flagged |
| Data checks | Files: type, size, page and zip limits · Units: quote found in our text, unit named in it, no regions or central lines, count matches the stated count · Changes: need the filing's sentence · Parent: owner name matches company number · Before publishing: `make audit`, any quote or name not found blocks the batch · Over time: sampled accuracy, alert on drop |
| Human review | (1) A second model gives different units. Blind test: Opus sent 10 of 25 groups, caught 6 of 7 errors (current flags: 19 for 6; seen after scoring, to confirm) · (2) unexplained changes, flagged parents · (3) random 2–5% · ~5–10 min per group |

## 5. Assumptions

- The named company's own group accounts are used when it files them for the latest year; a higher UK parent
  only when it does not (JCB, Mace), otherwise flagged.
- Latest accounts are made up in 2025 or later.
- Regions are never units, even in mixed segments.
- Marking conventions (`eval/ANSWER_KEY_RULES.md`): revenue types are one business; categories count only with
  their own revenue; narrative parts need figures; name variants of one unit are one unit.
