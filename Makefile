COMPOSE = docker compose
RUN = $(COMPOSE) run --rm app
# Limit any step: SPLIT=development|held_out, or ONLY="1 6" (group ids or company numbers).
SEL = $(if $(SPLIT),--split $(SPLIT),$(if $(ONLY),--only $(ONLY)))
# Second reading of the planned pages: docling (default: the layout image, then the vision model on the few
# pages where Docling looks weak, if the host's Ollama has it) or vlm (the vision model on every planned page).
LAYOUT_ENGINE ?= docling
export LAYOUT_ENGINE
# step C extractor, parallel model requests, model builds (empty = defaults); passed into the container
export UNIT_EXTRACTOR PARALLEL UNIT_MODEL LLM_MODEL CHECK_MODEL ALLOW_RULES_FALLBACK

.PHONY: models build lock test lint preflight recon fetch read check-key locate layout score-locate extract score-extract compare score-compare enrich score-enrich db store results audit run shell

models:           ## pull the Ollama models for this machine (Apple Silicon: MLX builds, else standard); YES=1 skips the question
	@YES=$(YES) sh scripts/models.sh

build:            ## build the pipeline image
	$(COMPOSE) build

lock:             ## (re)generate uv.lock inside the container
	$(COMPOSE) run --rm --entrypoint uv app lock

test:             ## unit tests (no network)
	$(COMPOSE) run --rm --entrypoint pytest app -q

lint:             ## ruff lint + format check
	$(COMPOSE) run --rm --entrypoint sh app -c "ruff check src tests && ruff format --check src tests"

preflight:        ## check the API key and that the host's Ollama has every model (run by `make run`)
	$(RUN) preflight

recon:            ## Phase 0: scan Companies House for all 25 groups
	$(RUN) recon $(if $(ONLY),--only $(ONLY))

fetch:            ## Phase 1: download latest + prior group accounts
	$(RUN) fetch $(if $(ONLY),--only $(ONLY))

read:             ## Phase 2: page text for every document (text layer or OCR)
	$(RUN) read $(if $(ONLY),--only $(ONLY))

check-key:        ## answer-key quotes vs OCR text -> eval/key_check.html (page image beside OCR text)
	$(RUN) check-key $(if $(ONLY),--only $(ONLY)) $(if $(KEY),--key $(KEY))

shell:
	$(COMPOSE) run --rm --entrypoint bash app

locate:           ## step B: key pages + second-reading plan per filing (SPLIT=development to limit)
	$(RUN) locate $(if $(SPLIT),--split $(SPLIT))

layout:           ## step B: second reading: Docling, then the vision model on pages where Docling looks weak (if installed)
	$(if $(filter vlm,$(LAYOUT_ENGINE)),$(RUN) layout $(SEL),$(COMPOSE) run --rm layout layout $(SEL) && $(RUN) escalate $(SEL))

score-locate:     ## step B: compare located pages with the answer key
	$(RUN) score-locate $(if $(SPLIT),--split $(SPLIT))

extract:          ## step C: units per filing, citations verified -> data/extract.json
	$(RUN) extract $(if $(SPLIT),--split $(SPLIT))

score-extract:    ## step C: compare extracted units with the answer key
	$(RUN) score-extract $(if $(SPLIT),--split $(SPLIT))

compare:          ## step D: prior-year changes per group, explained from the filing -> data/changes.json
	$(RUN) compare $(if $(SPLIT),--split $(SPLIT))

score-compare:    ## step D: compare changes with the answer key
	$(RUN) score-compare $(if $(SPLIT),--split $(SPLIT))

enrich:           ## step E: five dimensions per unit, cited (needs the host's Ollama; ENRICH_SELECTOR=rules without)
	$(RUN) enrich $(if $(SPLIT),--split $(SPLIT))

score-enrich:     ## step E: compare dimension answers with the answer key
	$(RUN) score-enrich $(if $(SPLIT),--split $(SPLIT))

db:               ## step F: start Postgres (localhost:5434)
	$(COMPOSE) up -d --wait db

store: db         ## step F: load results into Postgres as a new run; write the vector-index payload
	$(RUN) store $(if $(SPLIT),--split $(SPLIT))

results:          ## step G: results/units.json and results/units.csv (one record per unit)
	$(RUN) results $(SEL)

audit:            ## look up every quote in the results file in the filing text it cites; count anything made up
	$(RUN) audit $(SEL)

run:              ## EVERYTHING, end to end on all 25 groups (SPLIT/ONLY to limit; LAYOUT=0 skips the second reading)
	$(RUN) preflight
	$(RUN) recon $(SEL)
	$(RUN) fetch $(SEL)
	$(RUN) read $(SEL)
	$(RUN) locate $(SEL)
	$(if $(filter 0,$(LAYOUT)),@echo "LAYOUT=0: skipping the second reading",$(MAKE) layout)
	$(RUN) extract $(SEL)
	$(RUN) compare $(SEL)
	$(RUN) enrich $(SEL)
	$(COMPOSE) up -d --wait db
	$(RUN) store $(SEL)
	$(RUN) results $(SEL)
	$(RUN) audit $(SEL)
