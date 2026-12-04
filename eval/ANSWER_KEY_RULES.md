# Answer key: rules

The answer key (`eval/answer_key.json`) is the hand-labelled reference the pipeline is
scored against. It is drafted by reading the filed PDFs directly (page images, not our
OCR or parser output), so it is independent of the pipeline. Every entry is a draft
until a human sets `"verified": true`.

## What counts as a business unit

1. **Reportable segments / divisions named by the group** in the segment note,
   strategic report, or a turnover-by-class-of-business note. "The group has four
   divisions" is enough without revenue.
2. **Not units:** central/corporate costs, "other", eliminations, unallocated items,
   joint ventures reported only as an equity line.
3. **Regions are never units.** If segments are only regions, units come from the
   business description (e.g. sectors or brands the group describes as its parts) and
   the group is marked `reporting_basis: "geography_only"`. If the description does not
   name parts either, the group is one unit. If segments mix regions and businesses
   (`reporting_basis: "mixed"`, e.g. Tesco: UK & ROI, Central Europe, Booker), business
   segments stay as units and the regional ones are replaced by the businesses the group
   describes inside them. A change in how regions are drawn is a reporting change, not a
   unit change.
4. **Single business:** one unit named after the group. No invented splits.
5. **Which level:** units are the level the group reports with its own figures: its segments
   when it has a segment note; otherwise the split its accounts or strategic report give
   figures for (e.g. a subsidiary revenue table, per-division goodwill, turnover by type of
   business). Management groupings without their own figures, and lower levels (e.g. brands
   inside a division), are not separate units; they go in the description.
6. **Discontinued / held for sale:** still a unit if reported as a segment in the year,
   with `status_note`. Gone from the latest year but present in prior → `removed`.

## Judgement calls

These rules settle the cases where careful readers disagree. They apply to every group alike.

- **C1. Revenue by type of sale is not a split into units.** "New and used vehicles / aftersales",
  "care services / sale of units / management fees", "goods / services": one business, named after the group
  (rule 4). Classes of *business* (different activities, e.g. "packaging / recycling") remain units (rule 1).
- **C2. Product categories or brand families are units only with their own revenue figure.** When a group
  reports one segment, or only regional segments (rule 3), the categories or brand families it describes are
  units only if the accounts give each its own revenue; otherwise the group is one unit.
- **C3. Narrative mentions are not enough.** With no segment note, a business named only in narrative text
  (chairman's statement, case studies) is a unit only if the accounts give it figures or a sentence names the
  group's parts ("the group has three divisions: ..."), as rule 1 says.

## Change versus prior year

Compare the unit lists of the latest and prior filings:
`unchanged` (same unit, wording changes count as unchanged), `renamed`, `added`,
`removed`, `merged` (two or more prior units → one), `split` (one → several).

## Parent decision (groups where a higher UK entity also files group accounts)

`parent_decision` records which entity's accounts are the source and why, with quotes. Quotes may
come from a third filing (e.g. the brief's entity's own accounts), so each carries its own `path`
and `filer_company_number`. `source` then points at the chosen entity's filing.

## Dimensions (per unit)

`dimensions` holds the five answers: `offering`, `business_model`, `problem_solved`, `use_case`,
`customers`. Each is extractive: `{"answer": short phrase, "page", "printed_page", "quote"}`, where
the quote is the filing's own words that support the answer, or `{"answer": "not stated in filing"}`.
Inference beyond the text is not allowed (e.g. markets served are a use case, not a customer list).

## Page numbers

Every quote says which filing it is in: units, `excluded` and the top-level count statement are in
the latest filing; `prior_year.unit_count_statement` is in the prior filing; each change names its `doc`.

`page` is the 1-based **PDF page index** (what a PDF viewer shows in its page box),
not the folio printed on the page. `printed_page` is recorded too when visible.

## Record shape

```json
{
  "group_id": 1,
  "company_number": "04366849",
  "source": {"filer_company_number": "04366849", "made_up_date": "2025-12-31", "path": "data/raw/..."},
  "reporting_basis": "business_line | geography_only | single_business | mixed",
  "units": [
    {"name": "...", "basis": "business_line | product | geography", "description": "...",
     "page": 12, "printed_page": 10, "quote": "verbatim, <= 40 words", "status_note": null,
     "dimensions": {"offering": {"answer": "...", "page": 4, "printed_page": 2, "quote": "..."},
                    "problem_solved": {"answer": "not stated in filing"}, "...": "..."}}
  ],
  "prior_year": {
    "made_up_date": "2024-12-31",
    "units": ["..."],
    "changes": [{"change": "renamed", "from": ["..."], "to": ["..."], "doc": "latest | prior", "page": 0, "quote": "..."}]
  },
  "excluded": [{"name": "Corporate", "reason": "central costs"}],
  "notes": "...",
  "verified": false
}
```

## Scoring: matching names

- **C4. Spelling-level name differences are one unit:** a trailing "& other", "operations", "activities",
  "segment", "division", "business", or the group's brand in front ("Bibby Marine" = "Marine").
  `NAME_MATCH=strict` turns this off.
