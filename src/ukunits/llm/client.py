"""A minimal client for a local Ollama server: one question in, JSON of a fixed shape out.

Deterministic by construction: temperature 0 and a fixed seed, and every answer is cached on disk
under a fingerprint of (model, instructions, question, answer shape), so a rerun reads the cache
and gives exactly the same result without calling the model.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path

import httpx


def _profile(kind: str, model: str, started: float, body: dict | None = None, **extra) -> None:
    """PROFILE_LOG=<file>: one JSON line per model call (cache hits too), for profiling throughput.
    Ollama reports token counts and durations (nanoseconds) for prompt reading, generation and loading."""
    path = os.environ.get("PROFILE_LOG")
    if not path:
        return
    b = body or {}
    row = {"t": round(time.time(), 3), "stage": os.environ.get("PROFILE_STAGE", ""), "kind": kind, "model": model,
           "wall_s": round(time.perf_counter() - started, 3),
           "prompt_tokens": b.get("prompt_eval_count"), "prompt_s": round(b.get("prompt_eval_duration", 0) / 1e9, 3),
           "out_tokens": b.get("eval_count"), "out_s": round(b.get("eval_duration", 0) / 1e9, 3),
           "load_s": round(b.get("load_duration", 0) / 1e9, 3), **extra}  # fmt: skip
    with open(path, "a") as fh:
        fh.write(json.dumps(row) + "\n")


class LLMError(RuntimeError):
    """The model server could not be reached, or did not answer in the required shape."""


def pick_build(url: str, builds: tuple[str, ...]) -> str:
    """The first of a model's `builds` that the Ollama server has (MLX on Apple Silicon, the standard build
    elsewhere); the first build when it has none or cannot be reached, so messages name the preferred one.
    Answers are cached per build: a different build answers afresh, and its answers may differ slightly."""
    try:
        tags = httpx.get(f"{url.rstrip('/')}/api/tags", timeout=5).json().get("models", [])
    except (httpx.HTTPError, ValueError):
        return builds[0]
    have = {m.get("name") for m in tags} | {m.get("model") for m in tags}
    return next((b for b in builds if b in have), builds[0])


class OllamaClient:
    def __init__(
        self,
        url: str,
        model: str,
        cache_dir: Path,
        timeout: float = 600.0,
        num_ctx: int = 8192,
        max_tokens: int | None = None,
    ):
        self.url, self.model, self.cache_dir, self.timeout = url.rstrip("/"), model, cache_dir, timeout
        self.max_tokens = max_tokens  # cap on generated tokens (None = server default); guards against run-on output
        self.num_ctx = num_ctx  # the model's context window in tokens; a longer prompt would be cut silently

    @property
    def name(self) -> str:
        return f"ollama:{self.model}"

    def available(self) -> bool:
        """The server answers and has the model (cached answers would still serve a rerun)."""
        try:
            tags = httpx.get(f"{self.url}/api/tags", timeout=5).json().get("models", [])
        except (httpx.HTTPError, ValueError):
            return False
        return any(m.get("name") == self.model or m.get("model") == self.model for m in tags)

    def json(self, system: str, question: str, schema: dict) -> dict:
        payload = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": question}],
            "format": schema,  # the server constrains the output to this JSON schema
            "stream": False,
            "think": False,  # reasoning models: answer directly, no visible chain of thought
            "options": {"temperature": 0, "seed": 0, "num_ctx": self.num_ctx}
            | ({"num_predict": self.max_tokens} if self.max_tokens else {}),
        }
        key = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
        cached = self.cache_dir / f"{key}.json"
        started = time.perf_counter()
        if cached.exists():
            _profile("json_cached", self.model, started)
            return json.loads(cached.read_text())["answer"]
        try:
            r = httpx.post(f"{self.url}/api/chat", json=payload, timeout=self.timeout)
            r.raise_for_status()
            answer = json.loads(r.json()["message"]["content"])
        except (httpx.HTTPError, KeyError, json.JSONDecodeError) as e:
            raise LLMError(f"{self.name} at {self.url}: {e}") from e
        _profile("json", self.model, started, r.json(), chars=len(system) + len(question))
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        cached.write_text(json.dumps({"model": self.model, "question": question, "answer": answer}, indent=1))
        return answer

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Embedding vectors (an embedding model, e.g. bge-m3), cached per text."""
        out: list[list[float] | None] = []
        todo = []
        folder = self.cache_dir / "embed" / self.model.replace(":", "_")
        for t in texts:
            f = folder / (hashlib.sha256(t.encode()).hexdigest() + ".json")
            out.append(json.loads(f.read_text()) if f.exists() else None)
            if out[-1] is None:
                todo.append((len(out) - 1, t, f))
        for i in range(0, len(todo), 64):
            batch = todo[i : i + 64]
            try:
                started = time.perf_counter()
                r = httpx.post(f"{self.url}/api/embed", json={"model": self.model, "input": [t for _, t, _ in batch]},
                               timeout=self.timeout)  # fmt: skip
                r.raise_for_status()
                vectors = r.json()["embeddings"]
                _profile("embed", self.model, started, {"prompt_eval_count": r.json().get("prompt_eval_count"),
                                                        "load_duration": r.json().get("load_duration", 0)},
                         texts=len(batch))  # fmt: skip
            except (httpx.HTTPError, KeyError) as e:
                raise LLMError(f"{self.name} at {self.url}: {e}") from e
            folder.mkdir(parents=True, exist_ok=True)
            for (idx, _, f), v in zip(batch, vectors, strict=True):
                f.write_text(json.dumps(v))
                out[idx] = v
        return out  # type: ignore[return-value]

    def unload_all(self) -> None:
        """Unload every model the server holds and confirm it (two large models at once can exhaust memory)."""
        for _ in range(3):
            loaded = [m["name"] for m in httpx.get(f"{self.url}/api/ps", timeout=30).json().get("models", [])]
            if not loaded:
                return
            for m in loaded:
                httpx.post(f"{self.url}/api/generate", json={"model": m, "keep_alive": 0}, timeout=60)
        raise LLMError(f"models still loaded after unloading: {loaded}")

    def vision_text(self, prompt: str, images: list[bytes]) -> str:
        """Free text about images (a vision model), cached by the model, prompt and the images' sha256."""
        import base64

        hashes = [hashlib.sha256(b).hexdigest() for b in images]
        key = hashlib.sha256(json.dumps({"m": self.model, "p": prompt, "i": hashes}).encode()).hexdigest()
        cached = self.cache_dir / "vision" / f"{key}.json"
        if cached.exists():
            return json.loads(cached.read_text())["text"]
        body = {"model": self.model, "stream": False, "think": False,
                "options": {"temperature": 0, "seed": 0, "num_ctx": self.num_ctx}
                | ({"num_predict": self.max_tokens} if self.max_tokens else {}),
                "messages": [{"role": "user", "content": prompt,
                              "images": [base64.b64encode(b).decode() for b in images]}]}  # fmt: skip
        started = time.perf_counter()
        try:
            r = httpx.post(f"{self.url}/api/chat", json=body, timeout=self.timeout)
            r.raise_for_status()
            text, done = r.json()["message"]["content"], r.json().get("done_reason")
            _profile("vision", self.model, started, r.json(), images=len(images))
        except (httpx.HTTPError, KeyError) as e:
            raise LLMError(f"{self.name} at {self.url}: {e}") from e
        if done == "length":  # hit the output cap: a run-on answer, not a reading to trust (not cached)
            raise LLMError(f"{self.name}: output cut at {self.max_tokens} tokens")
        cached.parent.mkdir(parents=True, exist_ok=True)
        cached.write_text(json.dumps({"model": self.model, "text": text}))
        return text
