"""Paths and tunables in one place."""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

GROUPS_FILE = ROOT / "config" / "groups.json"  # the brief's 25 groups
SPLITS_FILE = ROOT / "config" / "splits.json"
DATA_DIR = ROOT / "data"
CACHE_DIR = DATA_DIR / "cache"  # model answers, keyed by model build and question
RECON_FILE = DATA_DIR / "recon" / "recon.json"
RAW_DIR = DATA_DIR / "raw"
MANIFEST_FILE = DATA_DIR / "manifest.json"
TEXT_DIR = DATA_DIR / "text"
READ_SUMMARY_FILE = DATA_DIR / "read_summary.json"
LOCATE_FILE = DATA_DIR / "locate.json"


def model_builds(env: str, preferred: str) -> tuple[str, ...]:
    """The Ollama builds of one model, in order of preference: the MLX build (Apple Silicon) first, then
    the standard build (NVIDIA, AMD or CPU). The app uses the first one the host's Ollama has (`make models`
    pulls the right one for the machine). Setting the environment variable names one build exactly."""
    if os.environ.get(env):  # set and not empty
        return (os.environ[env],)
    return (preferred, preferred.removesuffix("-mlx")) if preferred.endswith("-mlx") else (preferred,)


# Second reading of the planned pages: Docling reads them all (the layout image, CPU only, no model),
# then the vision model re-reads the few pages where that may not be enough, if the host's Ollama has it.
# LAYOUT_ENGINE=vlm: the vision model reads every planned page instead (~8x slower, data/layout_vlm).
LAYOUT_ENGINE = os.environ.get("LAYOUT_ENGINE", "docling")
VLM_MODELS = model_builds("VLM_MODEL", "qwen3.6:35b-mlx")
VLM_ESCALATE = os.environ.get("VLM_ESCALATE", "auto")  # "auto": when the model is available; "off": never
ESCALATE_LOW_CONF_SHARE = 0.2  # Tesseract unsure of this share of a page's words (Unilever p139: 0.48)
LAYOUT_DIR = DATA_DIR / ("layout_vlm" if LAYOUT_ENGINE == "vlm" else "layout")
EXTRACT_FILE = DATA_DIR / "extract.json"
CHANGES_FILE = DATA_DIR / "changes.json"
VECTOR_PAYLOAD_FILE = DATA_DIR / "vector_payload.jsonl"
ENRICH_FILE = DATA_DIR / "enrich.json"
EVAL_DIR = ROOT / "eval"
RESULTS_DIR = ROOT / "results"
RESULTS_JSON = RESULTS_DIR / "units.json"
RESULTS_CSV = RESULTS_DIR / "units.csv"
ANSWER_KEY_FILE = EVAL_DIR / "answer_key.json"
KEY_CHECK_FILE = EVAL_DIR / "key_check.json"
KEY_CHECK_REPORT = EVAL_DIR / "key_check.html"
LOCATE_SCORE_FILE = EVAL_DIR / "locate_score.json"
EXTRACT_SCORE_FILE = EVAL_DIR / "extract_score.json"
COMPARE_SCORE_FILE = EVAL_DIR / "compare_score.json"
ENRICH_SCORE_FILE = EVAL_DIR / "enrich_score.json"

# Model requests in flight at once in the GPU steps (C, E; B uses LOCATE_PARALLEL): the server batches them (profile:
# 1.6x with 4 on an M4 Max). 1 = one filing at a time, as before.
PARALLEL = int(os.environ.get("PARALLEL", "4"))
# Step B stays one filing at a time: each filing sends a large embedding batch, and four at once drove the
# machine into swap (15 -> 26 GB in a minute). Its output does not depend on the order.
LOCATE_PARALLEL = int(os.environ.get("LOCATE_PARALLEL", "1"))

# Companies House allows 600 requests / 5 min per key; keep headroom for manual use.
CH_MAX_CALLS = 500
CH_WINDOW_SECONDS = 300.0

MAX_DOCUMENT_BYTES = 300 * 1024 * 1024

# Parallel page readers (OCR is one core each); Docker has 16 cores, leave 2 for the system.
READ_WORKERS = 14

# Steps B and C: pages found by meaning (bge-m3 + keywords) and units read by a local model
# under the written unit definitions, then checked by code. "rules" = the hand-written rules (regex), used when
# Ollama is missing.
LOCATOR = os.environ.get("LOCATOR", "search")  # "search" (by meaning, default) or "rules" (fallback)
UNIT_EXTRACTOR = os.environ.get("UNIT_EXTRACTOR", "model")  # "model" (default) or "rules" (fallback)
UNIT_MODELS = model_builds("UNIT_MODEL", "qwen3.6:35b-mlx")

# Second reading with Docling (layout-aware), only on pages a trigger picks: it recovers text plain OCR misses.
LAYOUT_MAX_PAGES = 14  # per document (step B selects up to 12)
LAYOUT_LOW_CONF_SHARE = 0.07  # share of words under confidence 60 that marks a page as struggled (set on dev data)
LAYOUT_MIN_TEXT_SHARE = 0.5  # Docling text shorter than this share of the primary text is not trusted
LAYOUT_WORKERS = 4
LAYOUT_THREADS = 3  # per worker: 4 x 3 = 12 cores; OMP_THREAD_LIMIT must equal this

# Step E: the four hard dimensions are chosen by a local open-weights LLM served by Ollama on the
# host (Apple GPU via MLX, or the standard build elsewhere); containers reach it at host.docker.internal.
# Override with LLM_URL / LLM_MODEL.
ENRICH_SELECTOR = os.environ.get("ENRICH_SELECTOR", "llm")  # or "rules" (cue scores only, no model)
LLM_URL = os.environ.get("LLM_URL", "http://host.docker.internal:11434")
LLM_MODELS = model_builds("LLM_MODEL", "qwen3.8:27b-mlx")
# Step E: passage mode, with sentence mode as fallback, every model
# answer checked by a second model. "sentence" = the earlier sentence selector only; ENRICH_SELECTOR=rules = no model.
ENRICH_MODE = os.environ.get("ENRICH_MODE", "passage")
CHECK_MODELS = model_builds("CHECK_MODEL", "qwen3.6:35b-mlx")
# The preferred build of each, as the experiments (all run on Apple Silicon) name them.
LLM_MODEL, CHECK_MODEL, VLM_MODEL = LLM_MODELS[0], CHECK_MODELS[0], VLM_MODELS[0]
EMBED_MODEL = os.environ.get("EMBED_MODEL", "bge-m3:latest")  # ranks the sentence fallback by meaning
LLM_CACHE_DIR = Path(os.environ["LLM_CACHE_DIR"]) if os.environ.get("LLM_CACHE_DIR") else CACHE_DIR / "llm"

# Step F: Postgres (docker compose service "db"); the app container gets DATABASE_URL from compose.
DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://ukunits:ukunits_local@localhost:5434/ukunits")
