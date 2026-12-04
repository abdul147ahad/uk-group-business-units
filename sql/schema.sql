-- Business units of UK groups: tables that sit beside the platform's data without changing it.
--
-- COMPANIES TABLE. The platform's consolidated companies table (one row per legal entity) is NOT altered:
-- business units are not legal entities. Everything here lives in schema `bu` and refers to companies by
-- company number, with the foreign key on our side. `platform.companies` below is only a stand-in so this
-- schema runs on its own; in production the references point at the real table (assumed unique on
-- company_number). When a higher UK parent files the group accounts (JCB, Mace), the units still belong to
-- the group row the platform knows (group_company_number); the filer is kept as provenance.
--
-- HISTORY. Nothing is overwritten or deleted. Each pipeline run is a row in bu.pipeline_run; each unit has
-- a stable identity (bu.business_unit; other names it has had in bu.unit_alias) and one version per filing
-- per run (bu.unit_version). Unchanged and renamed units keep their unit_id; added, split and merged units
-- get new ids, with the lineage in bu.unit_change. The view bu.current_unit picks each group's latest run
-- and filing; older versions stay queryable.
--
-- VECTOR DATABASE AND THE PRIMARY-COMPANY RULE. Only the primary company (most employees among the legal
-- entities sharing a URL: view bu.primary_company) shows in search. bu.unit_search_entry gives one row per
-- current unit with shown_under_company_number = that primary company, so a unit appears under the company
-- search actually shows (the group itself when it has no URL). Units are indexed in their own collection
-- (or with kind = business_unit), keyed by the stable unit_id: a new version upserts the same id, so search
-- holds no duplicates, and company entries are left exactly as they are. `make store` writes the payload
-- (id, text = name, description and stated dimensions, metadata) to data/vector_payload.jsonl; embedding it
-- is left to the platform's existing model. tests/test_store.py checks both rules: two entities on one URL
-- (the unit shows under the larger) and history (a second run keeps the unit's id and its old version).

CREATE SCHEMA IF NOT EXISTS platform;
CREATE SCHEMA IF NOT EXISTS bu;

-- Stand-in for the platform's table (created only if absent; never altered by this project).
CREATE TABLE IF NOT EXISTS platform.companies (
    company_number  text PRIMARY KEY,
    name            text NOT NULL,
    url             text,              -- website; several legal entities may share one
    employee_count  integer
);

-- One execution of the pipeline: what code and models produced the rows that point at it.
CREATE TABLE IF NOT EXISTS bu.pipeline_run (
    run_id          bigserial PRIMARY KEY,
    started_at      timestamptz NOT NULL DEFAULT now(),
    code_version    text NOT NULL,     -- git commit, or 'uncommitted'
    extractor       text NOT NULL,     -- e.g. model:qwen3.6:35b-mlx, or rules
    llm_model       text,              -- e.g. ollama:qwen3.8:27b-mlx; NULL when rules only
    notes           text
);

-- A downloaded accounts document. The sha256 identifies it: the same file is never stored twice.
CREATE TABLE IF NOT EXISTS bu.filing (
    filing_id               bigserial PRIMARY KEY,
    doc_sha256              char(64) NOT NULL UNIQUE,
    group_company_number    text NOT NULL REFERENCES platform.companies(company_number),  -- the group (table entity)
    filer_company_number    text NOT NULL,         -- who filed it: the group, or a higher UK parent
    source                  text NOT NULL CHECK (source IN ('table_entity', 'higher_parent')),
    made_up_date            date NOT NULL,
    transaction_id          text NOT NULL,         -- Companies House filing reference
    format                  text NOT NULL,         -- ixbrl | text_pdf | scanned_pdf | mixed_pdf
    pages                   integer,
    path                    text NOT NULL
);

-- Per run and group: which filings stood for the group, the parent check, how it reports, flags.
CREATE TABLE IF NOT EXISTS bu.group_result (
    run_id                  bigint NOT NULL REFERENCES bu.pipeline_run,
    group_company_number    text NOT NULL REFERENCES platform.companies(company_number),
    latest_filing_id        bigint REFERENCES bu.filing,
    prior_filing_id         bigint REFERENCES bu.filing,
    reporting_basis         text NOT NULL CHECK (reporting_basis IN
                              ('business_line', 'geography_only', 'single_business', 'mixed', 'none_found')),
    no_units_reason         text,              -- set when reporting_basis = 'none_found'
    flags                   text[] NOT NULL DEFAULT '{}',
    PRIMARY KEY (run_id, group_company_number)
);

-- A passage of a filing, cut by line numbers from our page text. Units, answers and changes cite it.
CREATE TABLE IF NOT EXISTS bu.evidence (
    evidence_id     bigserial PRIMARY KEY,
    filing_id       bigint NOT NULL REFERENCES bu.filing,
    page            integer NOT NULL CHECK (page >= 1),
    first_line      integer NOT NULL,
    last_line       integer NOT NULL CHECK (last_line >= first_line),
    reading         text NOT NULL CHECK (reading IN ('primary', 'layout')),  -- OCR/text layer/iXBRL, or Docling
    quote           text NOT NULL,
    page_text_sha1  char(40) NOT NULL,         -- fingerprint of the page text the quote was cut from
    -- a re-read page (new text) gives new rows; old quotes stay for the versions that cite them
    UNIQUE (filing_id, page, first_line, last_line, reading, page_text_sha1)
);

-- A business unit's identity across years (e.g. "Shell / Upstream"). Never deleted.
CREATE TABLE IF NOT EXISTS bu.business_unit (
    unit_id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    group_company_number    text NOT NULL REFERENCES platform.companies(company_number),
    created_run_id          bigint NOT NULL REFERENCES bu.pipeline_run
);

-- Every name a unit has been known by (spellings, renames), so a new filing finds the same unit.
CREATE TABLE IF NOT EXISTS bu.unit_alias (
    group_company_number    text NOT NULL,
    alias_key               text NOT NULL,     -- normalised name: lower case, '&' as 'and', no punctuation
    unit_id                 uuid NOT NULL REFERENCES bu.business_unit,
    PRIMARY KEY (group_company_number, alias_key)
);

-- What a unit was in one filing, as one run read it.
CREATE TABLE IF NOT EXISTS bu.unit_version (
    version_id      bigserial PRIMARY KEY,
    unit_id         uuid NOT NULL REFERENCES bu.business_unit,
    filing_id       bigint NOT NULL REFERENCES bu.filing,
    run_id          bigint NOT NULL REFERENCES bu.pipeline_run,
    name            text NOT NULL,
    description     text NOT NULL DEFAULT '',
    basis           text NOT NULL CHECK (basis IN ('business_line', 'product', 'geography')),
    UNIQUE (unit_id, filing_id, run_id)
);

CREATE TABLE IF NOT EXISTS bu.unit_version_evidence (
    version_id      bigint NOT NULL REFERENCES bu.unit_version,
    evidence_id     bigint NOT NULL REFERENCES bu.evidence,
    PRIMARY KEY (version_id, evidence_id)
);

-- The platform's 5 dimensions, per unit version. evidence_id NULL = "not stated in filing".
CREATE TABLE IF NOT EXISTS bu.unit_dimension (
    version_id      bigint NOT NULL REFERENCES bu.unit_version,
    dimension       text NOT NULL CHECK (dimension IN
                      ('offering', 'business_model', 'problem_solved', 'use_case', 'customers')),
    answer          text NOT NULL,
    evidence_id     bigint REFERENCES bu.evidence,
    method          text NOT NULL,             -- 'rules' or the model that chose the sentence
    PRIMARY KEY (version_id, dimension),
    CHECK ((evidence_id IS NULL) = (answer = 'not stated in filing'))
);

-- Parts set aside: central costs, regions, joint ventures, units that left the group.
CREATE TABLE IF NOT EXISTS bu.excluded_item (
    run_id          bigint NOT NULL REFERENCES bu.pipeline_run,
    filing_id       bigint NOT NULL REFERENCES bu.filing,
    name            text NOT NULL,
    reason          text NOT NULL,
    evidence_id     bigint REFERENCES bu.evidence
);

-- How units changed between a group's prior and latest filings, with the filing's explanation.
CREATE TABLE IF NOT EXISTS bu.unit_change (
    change_id           bigserial PRIMARY KEY,
    run_id              bigint NOT NULL REFERENCES bu.pipeline_run,
    group_company_number text NOT NULL,
    prior_filing_id     bigint NOT NULL REFERENCES bu.filing,
    latest_filing_id    bigint NOT NULL REFERENCES bu.filing,
    kind                text NOT NULL CHECK (kind IN ('unchanged', 'renamed', 'added', 'removed', 'merged', 'split')),
    from_unit_ids       uuid[] NOT NULL DEFAULT '{}',
    to_unit_ids         uuid[] NOT NULL DEFAULT '{}',
    evidence_id         bigint REFERENCES bu.evidence,
    flags               text[] NOT NULL DEFAULT '{}'
);

-- The platform's primary-company rule: per URL, the legal entity with the most employees.
CREATE OR REPLACE VIEW bu.primary_company AS
SELECT DISTINCT ON (lower(url)) lower(url) AS url, company_number AS primary_company_number
FROM platform.companies
WHERE url IS NOT NULL
ORDER BY lower(url), employee_count DESC NULLS LAST, company_number;

-- Each group's current state: its latest run, and that run's latest filing.
CREATE OR REPLACE VIEW bu.current_group AS
SELECT DISTINCT ON (group_company_number) *
FROM bu.group_result
ORDER BY group_company_number, run_id DESC;

-- Current units: versions from each group's latest run and latest filing.
CREATE OR REPLACE VIEW bu.current_unit AS
SELECT v.*, g.group_company_number
FROM bu.unit_version v
JOIN bu.current_group g ON g.run_id = v.run_id AND g.latest_filing_id = v.filing_id;

-- What goes into the vector database: one entry per current unit, keyed by the stable unit_id.
-- A unit is shown under the PRIMARY company for its group's URL (the one search shows), which may
-- differ from the entity that filed the accounts; with no URL on record, under the group itself.
CREATE OR REPLACE VIEW bu.unit_search_entry AS
SELECT
    u.unit_id,
    u.version_id,
    u.group_company_number,
    coalesce(p.primary_company_number, u.group_company_number) AS shown_under_company_number,
    u.name,
    concat_ws(E'\n', u.name || ': ' || u.description,
        (SELECT string_agg(d.dimension || ': ' || d.answer, E'\n' ORDER BY d.dimension)
           FROM bu.unit_dimension d WHERE d.version_id = u.version_id AND d.evidence_id IS NOT NULL)
    ) AS text_to_embed
FROM bu.current_unit u
JOIN platform.companies c ON c.company_number = u.group_company_number
LEFT JOIN bu.primary_company p ON p.url = lower(c.url);
