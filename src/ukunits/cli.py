"""Command line entry point: python -m ukunits.cli <command> [--only ID_OR_NUMBER ...]."""

from __future__ import annotations

import argparse
import json
import logging
import os

import httpx

from . import settings
from .companies_house.client import CompaniesHouse
from .companies_house.ratelimit import RateLimiter
from .jsonio import read_json, write_json


def companies_house() -> CompaniesHouse:
    limiter = RateLimiter(settings.CH_MAX_CALLS, settings.CH_WINDOW_SECONDS)
    return CompaniesHouse(os.environ.get("CH_API_KEY", ""), limiter)


def select(groups: list[dict], only: list[str] | None) -> list[dict]:
    if not only:
        return groups
    keys = set(only)
    return [g for g in groups if g["company_number"] in keys or str(g["id"]) in keys]


def cmd_recon(only: list[str] | None) -> None:
    from .pipeline import recon

    groups = select(read_json(settings.GROUPS_FILE)["groups"], only)
    result = recon.run(companies_house(), groups)
    if only and settings.RECON_FILE.exists():  # partial run: merge into the existing file
        merged = {r["group"]["id"]: r for r in read_json(settings.RECON_FILE)["groups"]}
        merged.update({r["group"]["id"]: r for r in result["groups"]})
        result["groups"] = [merged[k] for k in sorted(merged)]
    write_json(settings.RECON_FILE, result)
    out = settings.RECON_FILE.relative_to(settings.ROOT)
    print(f"\n{len(groups)} groups, {result['api_calls']} API calls -> {out}")


def cmd_fetch(only: list[str] | None) -> None:
    from .pipeline import fetch

    recon = read_json(settings.RECON_FILE)
    wanted = {g["id"] for g in select([r["group"] for r in recon["groups"]], only)}
    recon["groups"] = [r for r in recon["groups"] if r["group"]["id"] in wanted]
    previous = read_json(settings.MANIFEST_FILE) if settings.MANIFEST_FILE.exists() else {}
    result = fetch.run(companies_house(), recon, previous, settings.RAW_DIR, settings.ROOT, settings.MAX_DOCUMENT_BYTES)
    if only:  # keep documents of groups not in this run
        ran = {r["group"]["id"] for r in recon["groups"]}
        kept = [d for d in previous.get("documents", []) if d["group_id"] not in ran]
        result["documents"] = kept + result["documents"]
    write_json(settings.MANIFEST_FILE, result)
    ok = sum(d["status"] == "ok" for d in result["documents"])
    print(
        f"\n{ok}/{len(result['documents'])} documents ok, {result['api_calls_this_run']} API calls "
        f"-> {settings.MANIFEST_FILE.relative_to(settings.ROOT)}"
    )


def cmd_read(only: list[str] | None) -> None:
    from .pipeline import read

    docs = read_json(settings.MANIFEST_FILE)["documents"]
    if only:
        keys = set(only)
        docs = [d for d in docs if keys & {str(d["group_id"]), d["company_number"], d["filer_company_number"]}]
    result = read.run(docs, settings.ROOT, settings.TEXT_DIR, settings.READ_WORKERS)
    write_json(settings.READ_SUMMARY_FILE, result)
    print(
        f"\n{result['documents_read']} documents, {result['pages']} pages in {result['wall_seconds']}s "
        f"({result['cpu_seconds']} CPU-s) -> {settings.TEXT_DIR.relative_to(settings.ROOT)}"
    )


def _page_finder() -> dict:
    """Step B: pages ranked by meaning (embedding model), then checked by the unit model. Without the
    embedding model, keyword (regex) scoring is used; without the unit model, the ranking alone selects."""
    if settings.LOCATOR != "search":
        return {}
    from .llm.client import OllamaClient, pick_build
    from .locate.search import model_classifier

    embed = OllamaClient(settings.LLM_URL, settings.EMBED_MODEL, settings.LLM_CACHE_DIR, timeout=1800)
    if not embed.available():
        print(f"NOTE: embedding model {settings.EMBED_MODEL} not available; step B uses keyword (regex) scoring.")
        return {}
    model = pick_build(settings.LLM_URL, settings.UNIT_MODELS)
    checker = OllamaClient(settings.LLM_URL, model, settings.LLM_CACHE_DIR, timeout=600, num_ctx=8192, max_tokens=60)
    if not checker.available():
        print(f"NOTE: model {model} not available; step B pages are not checked by a model.")
        return {"embed": embed.embed}
    return {"embed": embed.embed, "classify": model_classifier(checker)}


def _unit_extractor():
    """Step C reads units with the host's model; without it, the rules extractor is used."""
    if settings.UNIT_EXTRACTOR != "model":
        return "rules", None
    from .llm.client import OllamaClient, pick_build

    model = pick_build(settings.LLM_URL, settings.UNIT_MODELS)
    client = OllamaClient(settings.LLM_URL, model, settings.LLM_CACHE_DIR, timeout=1800, num_ctx=32768,
                          max_tokens=3000)  # fmt: skip
    if client.available():
        return settings.UNIT_EXTRACTOR, client
    print(f"NOTE: unit model {model} not available; step C uses the hand-written rules.")
    return "rules", None


def cmd_locate(only: list[str] | None) -> None:
    from .pipeline import locate

    docs = read_json(settings.MANIFEST_FILE)["documents"]
    if only:
        keys = set(only)
        docs = [d for d in docs if keys & {str(d["group_id"]), d["company_number"], d["filer_company_number"]}]
    result = locate.run(
        docs,
        settings.TEXT_DIR,
        max_layout_pages=settings.LAYOUT_MAX_PAGES,
        low_conf_share=settings.LAYOUT_LOW_CONF_SHARE,
        parallel=settings.LOCATE_PARALLEL,
        **_page_finder(),
    )
    if only and settings.LOCATE_FILE.exists():  # partial run: keep other documents' results
        ran = {d["path"] for d in result["documents"]}
        kept = [d for d in read_json(settings.LOCATE_FILE)["documents"] if d["path"] not in ran]
        result["documents"] = kept + result["documents"]
    write_json(settings.LOCATE_FILE, result)
    n = len(result["documents"])
    print(f"\n{n} documents located -> {settings.LOCATE_FILE.relative_to(settings.ROOT)}")


def cmd_layout(only: list[str] | None) -> None:
    """Docling: run in the layout image (docker compose run --rm layout layout). LAYOUT_ENGINE=vlm: the app image."""
    from .pipeline import layout

    docs = read_json(settings.LOCATE_FILE)["documents"]
    if only:
        keys = set(only)
        docs = [d for d in docs if keys & {str(d["group_id"]), d["filer_company_number"]}]
    vlm_reader = None
    if settings.LAYOUT_ENGINE == "vlm":  # runs in the app image; the model is the host's Ollama
        vlm_reader = _vlm_reader()
        if vlm_reader is None:
            raise SystemExit(
                f"vision model ({' or '.join(settings.VLM_MODELS)}) not available: run `make models`, or drop "
                "LAYOUT_ENGINE=vlm to use Docling (the default)"
            )
    result = layout.run(
        docs,
        settings.ROOT,
        settings.TEXT_DIR,
        settings.LAYOUT_DIR,
        workers=settings.LAYOUT_WORKERS,
        threads=settings.LAYOUT_THREADS,
        min_text_share=settings.LAYOUT_MIN_TEXT_SHARE,
        engine=settings.LAYOUT_ENGINE,
        vlm_reader=vlm_reader,
    )
    if vlm_reader is not None:
        vlm_reader.client.unload_all()
    print(
        f"\n{result['pages_read']} pages read with {settings.LAYOUT_ENGINE} in {result['wall_seconds']}s "
        f"({result['already_done']} already done, {result['untrusted']} not trusted) "
        f"-> {settings.LAYOUT_DIR.relative_to(settings.ROOT)}"
    )


def _vlm_reader():
    """The vision model reader, or None when the host's Ollama does not have the model."""
    from .documents.vlm import MAX_TOKENS, VLMReader
    from .llm.client import OllamaClient, pick_build

    model = pick_build(settings.LLM_URL, settings.VLM_MODELS)
    client = OllamaClient(settings.LLM_URL, model, settings.LLM_CACHE_DIR, timeout=900, num_ctx=16384,
                          max_tokens=MAX_TOKENS)  # fmt: skip
    return VLMReader(client) if client.available() else None


def cmd_escalate(only: list[str] | None) -> None:
    """After Docling, the vision model re-reads the few pages Docling's reading may not be enough for,
    when the host's Ollama has the model. Without it, the run carries on with Docling's readings."""
    from .pipeline import layout

    if settings.LAYOUT_ENGINE != "docling" or settings.VLM_ESCALATE == "off":
        print(f"vision re-reads skipped (LAYOUT_ENGINE={settings.LAYOUT_ENGINE}, VLM_ESCALATE={settings.VLM_ESCALATE})")
        return
    docs = read_json(settings.LOCATE_FILE)["documents"]
    if only:
        keys = set(only)
        docs = [d for d in docs if keys & {str(d["group_id"]), d["filer_company_number"]}]
    vlm_reader = _vlm_reader()
    kwargs = {"low_conf_share": settings.ESCALATE_LOW_CONF_SHARE, "min_text_share": settings.LAYOUT_MIN_TEXT_SHARE}
    result = layout.escalate(docs, settings.ROOT, settings.TEXT_DIR, settings.LAYOUT_DIR, vlm_reader=vlm_reader,
                             **kwargs)  # fmt: skip
    if vlm_reader is None:
        if result["picked"]:
            print(
                f"\nNOTE: vision model ({' or '.join(settings.VLM_MODELS)}) not available, so {result['picked']} "
                "pages keep Docling's reading. `make models` installs it."
            )
        return
    vlm_reader.client.unload_all()
    print(
        f"\n{result['picked']} pages re-read with {vlm_reader.name} in {result['wall_seconds']}s: "
        f"{result['replaced']} replaced Docling's reading, {result['rejected']} not trusted (Docling's kept)"
    )


def cmd_score_locate(only: list[str] | None) -> None:
    from .evaluation import locate_score

    key = read_json(settings.ANSWER_KEY_FILE)
    if only:
        key["groups"] = [g for g in key["groups"] if set(only) & {str(g["group_id"]), g["company_number"]}]
    hard = read_json(settings.KEY_CHECK_FILE) if settings.KEY_CHECK_FILE.exists() else []
    result = locate_score.score(key, read_json(settings.LOCATE_FILE), hard)
    write_json(settings.LOCATE_SCORE_FILE, result)
    for r in result["pages"]:
        mark = "ok " if r["selected"] else ("run" if r["located"] else "MISS")
        print(f"{mark:<4} {r['group'][:26]:<26} {r['doc']:<6} p{r['page']:<4} {','.join(r['kinds'])}")
    for h in result["hard_pages"]:
        planned = ", ".join(h["triggers"]) or "NOT PLANNED"
        print(f"hard page {h['group'][:26]:<26} {h['doc']:<6} p{h['page']:<4} Docling: {planned}")
    print(json.dumps(result["summary"], indent=2))


def cmd_extract(only: list[str] | None) -> None:
    from .pipeline import extract

    docs = read_json(settings.LOCATE_FILE)["documents"]
    if only:
        keys = set(only)
        docs = [d for d in docs if keys & {str(d["group_id"]), d["filer_company_number"]}]
    groups = {g["id"]: g["name"] for g in read_json(settings.GROUPS_FILE)["groups"]}
    manifest = read_json(settings.MANIFEST_FILE)["documents"]
    name, client = _unit_extractor()
    result = extract.run(docs, manifest, groups, settings.TEXT_DIR, settings.LAYOUT_DIR, name, client,
                         parallel=settings.PARALLEL)  # fmt: skip
    if only and settings.EXTRACT_FILE.exists():  # partial run: keep other documents' results
        ran = {d["path"] for d in result["documents"]}
        kept = [d for d in read_json(settings.EXTRACT_FILE)["documents"] if d["path"] not in ran]
        result["documents"] = kept + result["documents"]
    write_json(settings.EXTRACT_FILE, result)
    print(f"\n{len(result['documents'])} documents extracted -> {settings.EXTRACT_FILE.relative_to(settings.ROOT)}")


def cmd_score_extract(only: list[str] | None) -> None:
    from .evaluation import extract_score

    key = read_json(settings.ANSWER_KEY_FILE)
    if only:
        key["groups"] = [g for g in key["groups"] if set(only) & {str(g["group_id"]), g["company_number"]}]
    result = extract_score.score(key, read_json(settings.EXTRACT_FILE))
    write_json(settings.EXTRACT_SCORE_FILE, result)
    for r in result["groups"]:
        ok = "ok " if r["found"] == r["key"] and not r["extra"] else "BAD"
        basis = f" basis {r['basis_got']}" + (
            f" (key {r['basis_key']})" if r.get("basis_key") not in (None, r["basis_got"]) else ""
        )
        missing = f" missing {r['missing']}" if r["missing"] else ""
        extra = f" extra {r['extra']}" if r["extra"] else ""
        print(f"{ok} {r['group'][:24]:<24} {r['year']:<6} {r['found']}/{r['key']}{basis}{missing}{extra}")
    print(json.dumps(result["summary"], indent=2))


def cmd_compare(only: list[str] | None) -> None:
    from .pipeline import compare

    manifest = read_json(settings.MANIFEST_FILE)["documents"]
    ids = {int(i) for i in only if i.isdigit()} if only else None
    located = read_json(settings.LOCATE_FILE)
    result = compare.run(
        read_json(settings.EXTRACT_FILE), located, manifest, settings.TEXT_DIR, ids, settings.LAYOUT_DIR
    )
    if only and settings.CHANGES_FILE.exists():  # partial run: keep other groups' results
        ran = {g["group_id"] for g in result["groups"]}
        result["groups"] = sorted(
            [g for g in read_json(settings.CHANGES_FILE)["groups"] if g["group_id"] not in ran] + result["groups"],
            key=lambda g: g["group_id"],
        )
    write_json(settings.CHANGES_FILE, result)
    print(f"\n{len(result['groups'])} groups compared -> {settings.CHANGES_FILE.relative_to(settings.ROOT)}")


def cmd_score_compare(only: list[str] | None) -> None:
    from .evaluation import compare_score

    key = read_json(settings.ANSWER_KEY_FILE)
    if only:
        key["groups"] = [g for g in key["groups"] if set(only) & {str(g["group_id"]), g["company_number"]}]
    result = compare_score.score(key, read_json(settings.CHANGES_FILE))
    write_json(settings.COMPARE_SCORE_FILE, result)
    for r in result["groups"]:
        ok = "ok " if r["found"] == r["changes_in_key"] and not r["invented"] else "BAD"
        print(
            f"{ok} {r['group'][:24]:<24} changes {r['found']}/{r['changes_in_key']} "
            f"unchanged {r['unchanged_found']}/{r['unchanged_in_key']}"
            f"{' missed ' + str(r['missed']) if r['missed'] else ''}"
            f"{' invented ' + str(r['invented']) if r['invented'] else ''}"
            f"{'' if r['same_filings'] else ' DIFFERENT FILINGS'}"
        )
    print(json.dumps(result["summary"], indent=2))


def cmd_enrich(only: list[str] | None) -> None:
    from .pipeline import enrich

    manifest = read_json(settings.MANIFEST_FILE)["documents"]
    ids = {int(i) for i in only if i.isdigit()} if only else None
    located = read_json(settings.LOCATE_FILE)
    groups = {g["id"]: g["name"] for g in read_json(settings.GROUPS_FILE)["groups"]}
    selector = reader = checker = client = None
    if settings.ENRICH_SELECTOR == "llm":
        from .enrich.passages import DEFINITIONS, PassageReader
        from .enrich.selector import Checker, LLMSelector
        from .llm.client import OllamaClient, pick_build

        model = pick_build(settings.LLM_URL, settings.LLM_MODELS)  # the build this machine has (make models)
        client = OllamaClient(settings.LLM_URL, model, settings.LLM_CACHE_DIR)
        if client.available():
            selector = LLMSelector(client)
            if (
                settings.ENRICH_MODE == "passage"
            ):  # whole pages as numbered lines; the model cites lines (a long context)
                reader = PassageReader(OllamaClient(settings.LLM_URL, model, settings.LLM_CACHE_DIR,
                                                    timeout=1800, num_ctx=32768))  # fmt: skip
                embed_client = OllamaClient(settings.LLM_URL, settings.EMBED_MODEL, settings.LLM_CACHE_DIR)
                if embed_client.available():  # the sentence fallback ranks candidates by meaning
                    from .enrich import enricher

                    enricher.EMBEDDER = embed_client.embed
                else:
                    print(f"WARNING: embedding model {settings.EMBED_MODEL} not available; keyword ranking is used.")
                check_model = pick_build(settings.LLM_URL, settings.CHECK_MODELS)
                check_client = OllamaClient(settings.LLM_URL, check_model, settings.LLM_CACHE_DIR)
                if check_client.available():
                    checker = Checker(check_client, DEFINITIONS)
                else:
                    print(f"WARNING: check model {check_model} not available; answers are not checked.")
        else:  # still runs end to end; answers say method "rules"
            print(
                f"WARNING: {client.name} not reachable at {settings.LLM_URL}; the four hard dimensions fall back to "
                "rules. Start Ollama with that model, or set ENRICH_SELECTOR=rules."
            )
    args = (read_json(settings.EXTRACT_FILE), located, manifest, groups, settings.TEXT_DIR, ids, selector, reader)
    if checker is not None:
        # One large model in memory at a time: pass 1 reads (fills the cache), pass 2 checks (reads from cache).
        enrich.run(*args, None, settings.LAYOUT_DIR, settings.PARALLEL)
        client.unload_all()
    result = enrich.run(*args, checker, settings.LAYOUT_DIR, settings.PARALLEL)
    if client is not None:
        client.unload_all()
    if only and settings.ENRICH_FILE.exists():  # partial run: keep other groups' results
        ran = {g["group_id"] for g in result["groups"]}
        kept = [g for g in read_json(settings.ENRICH_FILE)["groups"] if g["group_id"] not in ran]
        result["groups"] = sorted(kept + result["groups"], key=lambda g: g["group_id"])
    write_json(settings.ENRICH_FILE, result)
    print(f"\n{len(result['groups'])} groups enriched -> {settings.ENRICH_FILE.relative_to(settings.ROOT)}")


def cmd_score_enrich(only: list[str] | None) -> None:
    from .evaluation import enrich_score

    key = read_json(settings.ANSWER_KEY_FILE)
    if only:
        key["groups"] = [g for g in key["groups"] if set(only) & {str(g["group_id"]), g["company_number"]}]
    result = enrich_score.score(key, read_json(settings.ENRICH_FILE))
    write_json(settings.ENRICH_SCORE_FILE, result)
    print(f"{'dimension':<15} " + " ".join(f"{o:>9}" for o in ("agree", "different", "missed", "extra", "both_not")))
    for dim, c in result["summary"].items():
        print(
            f"{dim:<15} " + " ".join(f"{c.get(o, 0):>9}" for o in ("agree", "different", "missed", "extra", "both_not"))
        )


def cmd_store(only: list[str] | None) -> None:
    """Load the run's results into Postgres as a new run (history kept)."""
    import psycopg

    from .pipeline import store

    ids = {int(i) for i in only if i.isdigit()} if only else None
    if settings.ENRICH_SELECTOR == "llm":
        from .llm.client import pick_build

        llm = f"ollama:{pick_build(settings.LLM_URL, settings.LLM_MODELS)}"
    else:
        llm = None
    with psycopg.connect(settings.DATABASE_URL) as conn:  # one transaction: the whole run, or nothing
        result = store.run(
            conn,
            read_json(settings.GROUPS_FILE)["groups"],
            read_json(settings.MANIFEST_FILE)["documents"],
            read_json(settings.EXTRACT_FILE),
            read_json(settings.CHANGES_FILE) if settings.CHANGES_FILE.exists() else {},
            read_json(settings.ENRICH_FILE) if settings.ENRICH_FILE.exists() else {},
            version=store.code_version(settings.ROOT),
            llm_model=llm,
            group_ids=ids,
        )
        entries = store.export_search_entries(conn, settings.VECTOR_PAYLOAD_FILE)
    print(
        f"\nrun {result['run_id']}: {result['groups']} groups stored in Postgres; {entries} units ready to index "
        f"-> {settings.VECTOR_PAYLOAD_FILE.relative_to(settings.ROOT)}"
    )


def cmd_results(only: list[str] | None) -> None:
    """Write the results file: one record per business unit, as JSON and CSV."""
    from .pipeline import results

    def load(path):
        return read_json(path) if path.exists() else {}

    ids = {int(i) for i in only if i.isdigit()} if only else None
    records = results.build(
        read_json(settings.GROUPS_FILE)["groups"], read_json(settings.MANIFEST_FILE)["documents"],
        load(settings.RECON_FILE), load(settings.EXTRACT_FILE), load(settings.CHANGES_FILE),
        load(settings.ENRICH_FILE), ids,
    )  # fmt: skip
    results.write(records, settings.RESULTS_JSON, settings.RESULTS_CSV)
    units = sum(r["unit"] is not None for r in records)
    groups = len({r["group"]["company_number"] for r in records})
    print(
        f"\n{len(records)} records ({units} units, {len(records) - units} 'no units') for {groups} groups -> "
        f"{settings.RESULTS_JSON.relative_to(settings.ROOT)}, {settings.RESULTS_CSV.relative_to(settings.ROOT)}"
    )


def cmd_audit(only: list[str] | None) -> None:
    """Look up every quote in the results file in the stored text of the filing it cites (no model calls)."""
    from functools import cache

    from .documents.loader import document_text
    from .pipeline import audit

    docs = {d["transaction_id"]: d for d in read_json(settings.MANIFEST_FILE)["documents"] if d.get("status") == "ok"}

    @cache
    def doc(transaction_id: str):
        d = docs.get(transaction_id)
        return document_text(d, settings.TEXT_DIR, settings.LAYOUT_DIR) if d else None

    def page_texts(transaction_id: str, page: int) -> list[str]:
        d = doc(transaction_id)
        readings = [d.page_text(page, reading) for reading in ("primary", "layout")] if d else []
        return [p.text for p in readings if p is not None]

    records = read_json(settings.RESULTS_JSON)["records"]
    if only:
        numbers = {g["company_number"] for g in select(read_json(settings.GROUPS_FILE)["groups"], only)}
        records = [r for r in records if r["group"]["company_number"] in numbers]
    result = audit.audit(records, page_texts)
    print(audit.report(result))
    if result["failures"]:
        raise SystemExit(1)


def cmd_check_key(only: list[str] | None, key_path: str | None = None) -> None:
    import pypdfium2 as pdfium

    from .documents.ocr import render_png
    from .evaluation import key_check, report
    from .evidence.quotes import DEFAULT_THRESHOLD

    key_file = (settings.ROOT / key_path) if key_path else settings.ANSWER_KEY_FILE
    key = read_json(key_file)
    if "groups" not in key:  # a single draft group record
        key = {"groups": [key]}
    report_file = key_file.with_suffix(".check.html") if key_path else settings.KEY_CHECK_REPORT
    if only:
        key["groups"] = [g for g in key["groups"] if set(only) & {str(g["group_id"]), g["company_number"]}]
    rows = key_check.check(key, settings.TEXT_DIR, DEFAULT_THRESHOLD, settings.LAYOUT_DIR)
    if not key_path:
        write_json(settings.KEY_CHECK_FILE, [{k: v for k, v in r.items() if k != "page_text"} for r in rows])

    def page_png(path: str, page: int) -> bytes:
        pdf = pdfium.PdfDocument(str(settings.ROOT / path))
        try:
            return render_png(pdf, page - 1, dpi=110)
        finally:
            pdf.close()

    html = report.render(rows, page_png, "Answer key vs OCR text", DEFAULT_THRESHOLD)
    report_file.write_text(html)
    for r in rows:
        flag = "ok " if r["found"] else "BAD"
        print(f"{r['score']:.3f} {flag} {r['group_name'][:24]:<24} {r['doc']:<6} p{r['page']:<4} {r['label']}")
    found = sum(r["found"] for r in rows)
    either = sum(r.get("found_any", r["found"]) for r in rows)
    print(
        f"\n{found}/{len(rows)} quotes found in the primary reading, {either}/{len(rows)} in either reading "
        f"(primary or second reading) -> {report_file.relative_to(settings.ROOT)}"
    )


def cmd_preflight(only: list[str] | None) -> None:
    """Before a run: the Companies House key is set and the host's Ollama has every model the pipeline uses.
    Without the models the pipeline would fall back to the hand-written rules (far less accurate, see the design note),
    so a run stops here unless ALLOW_RULES_FALLBACK=1 asks for that on purpose."""
    from .llm.client import pick_build

    problems = []
    if not os.environ.get("CH_API_KEY"):
        problems.append("CH_API_KEY is not set: put your Companies House key in .env (see README, Setup).")
    needed = []
    if settings.UNIT_EXTRACTOR == "model":
        needed += [("step B/C: pages and units", settings.UNIT_MODELS)]
    if settings.ENRICH_SELECTOR != "rules":
        needed += [("step E: reader", settings.LLM_MODELS), ("step E: checker", settings.CHECK_MODELS)]
    needed += [("steps B/E: embeddings", (settings.EMBED_MODEL,))]
    try:
        tags = httpx.get(f"{settings.LLM_URL.rstrip('/')}/api/tags", timeout=5).json().get("models", [])
        have = {m.get("name") for m in tags} | {m.get("model") for m in tags}
        reachable = True
    except (httpx.HTTPError, ValueError):
        have, reachable = set(), False
    print(f"Ollama at {settings.LLM_URL}: {'reachable' if reachable else 'NOT reachable'}")
    for what, builds in needed:
        build = pick_build(settings.LLM_URL, builds) if reachable else builds[0]
        ok = build in have
        print(f"  {'ok     ' if ok else 'MISSING'} {build:24s} {what}")
        if not ok:
            problems.append(f"model {' or '.join(builds)} is missing ({what})")
    if not reachable:
        problems.insert(0, "Ollama is not running on this machine: install it (ollama.com/download) and start it.")
    if problems:
        print("\n".join(["", "Cannot start the run:", *(f"- {x}" for x in problems),
                         "Then run `make models` on the host to pull the models (it shows sizes and asks first).",
                         "To run anyway with the hand-written rules instead of the models (much less accurate): "
                         "make run ALLOW_RULES_FALLBACK=1"]))  # fmt: skip
        if os.environ.get("ALLOW_RULES_FALLBACK") != "1":
            raise SystemExit(1)
        print("ALLOW_RULES_FALLBACK=1: continuing; steps without their model use the hand-written rules and say so.")
    else:
        print("Pre-flight checks passed.")


COMMANDS = {
    "preflight": cmd_preflight,
    "recon": cmd_recon,
    "fetch": cmd_fetch,
    "read": cmd_read,
    "check-key": cmd_check_key,
    "locate": cmd_locate,
    "score-locate": cmd_score_locate,
    "layout": cmd_layout,
    "escalate": cmd_escalate,
    "extract": cmd_extract,
    "score-extract": cmd_score_extract,
    "compare": cmd_compare,
    "score-compare": cmd_score_compare,
    "enrich": cmd_enrich,
    "score-enrich": cmd_score_enrich,
    "store": cmd_store,
    "results": cmd_results,
    "audit": cmd_audit,
}


def main() -> None:
    p = argparse.ArgumentParser(prog="ukunits")
    p.add_argument("command", choices=COMMANDS)
    p.add_argument("--only", nargs="*", help="limit to group ids or company numbers")
    p.add_argument(
        "--split",
        choices=["development", "development_tune", "development_check", "held_out"],
        help="limit to one split of config/splits.json",
    )
    p.add_argument("--key", help="check-key: a draft answer-key file instead of eval/answer_key.json")
    args = p.parse_args()
    if args.split:  # a split is a list of group ids
        if args.only:
            p.error("use --only or --split, not both")
        args.only = [str(i) for i in read_json(settings.SPLITS_FILE)[args.split]]
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if args.command == "check-key":
        cmd_check_key(args.only, args.key)
    else:
        COMMANDS[args.command](args.only)


if __name__ == "__main__":
    main()
