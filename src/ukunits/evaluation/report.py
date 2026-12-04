"""Self-contained HTML page for reviewing evidence: page image beside its OCR text.

Each quote gets a card: the rendered page on the left, the page's OCR text on the
right with the matched passage highlighted, and the match score. Images are embedded
as base64 so the file opens anywhere with no server and no network access.
"""

from __future__ import annotations

import base64
import html
from collections.abc import Callable

CSS = """
:root { --bg:#fafaf8; --card:#fff; --ink:#1d1d1b; --muted:#6b6b66; --line:#e4e2dc; --mark:#ffe58a;
        --ok:#1f7a3f; --bad:#b3261e; }
@media (prefers-color-scheme: dark) { :root { --bg:#161615; --card:#1f1f1d; --ink:#ecebe6; --muted:#a3a29b;
        --line:#34332f; --mark:#6b5a12; --ok:#6fcf8e; --bad:#f2867e; } }
* { box-sizing: border-box; }
body { margin:0; background:var(--bg); color:var(--ink); font:15px/1.5 -apple-system, "Segoe UI", sans-serif; }
main { max-width:1280px; margin:0 auto; padding:32px 16px 64px; }
h1 { font-size:24px; margin:0 0 4px; } h2 { font-size:19px; margin:40px 0 12px; }
.sub { color:var(--muted); margin:0 0 24px; }
table.sum { border-collapse:collapse; width:100%; margin-bottom:8px; font-size:14px; }
table.sum th, table.sum td { text-align:left; padding:6px 10px; border-bottom:1px solid var(--line); }
.card { background:var(--card); border:1px solid var(--line); border-radius:10px; margin:16px 0; overflow:hidden; }
.head { display:flex; gap:12px; align-items:baseline; flex-wrap:wrap; padding:12px 16px; border-bottom:1px solid var(--line); }
.head b { font-size:16px; } .meta { color:var(--muted); font-size:13px; }
.score { margin-left:auto; font-weight:600; font-variant-numeric:tabular-nums; }
.ok { color:var(--ok); } .bad { color:var(--bad); }
.quote { padding:10px 16px; border-bottom:1px solid var(--line); font-style:italic; }
.body { display:grid; grid-template-columns:minmax(0,1fr) minmax(0,1fr); }
.body img { width:100%; display:block; border-right:1px solid var(--line); background:#fff; }
.body pre { margin:0; padding:14px 16px; white-space:pre-wrap; word-break:break-word; font:12px/1.5 ui-monospace, Menlo, monospace;
            max-height:900px; overflow:auto; }
mark { background:var(--mark); color:inherit; padding:1px 0; }
@media (max-width: 760px) { .body { grid-template-columns:1fr; } .body img { border-right:0; border-bottom:1px solid var(--line); } }
"""


def _highlight(text: str, start: int, end: int) -> str:
    return (
        html.escape(text[:start])
        + "<mark id='hit'>"
        + html.escape(text[start:end])
        + "</mark>"
        + html.escape(text[end:])
    )


def render(rows: list[dict], page_png: Callable[[str, int], bytes], title: str, threshold: float) -> str:
    """`page_png(path, page)` returns PNG bytes for a document page (injected, so this module stays pure)."""
    found = sum(r["found"] for r in rows)
    out = [
        f"<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width, initial-scale=1'><title>{html.escape(title)}</title><style>{CSS}</style></head><body><main>",
        f"<h1>{html.escape(title)}</h1><p class='sub'>{found} of {len(rows)} quotes found in the OCR text "
        f"(match score &ge; {threshold:.2f}). Left: the page image. Right: our OCR text of that page, match highlighted.</p>",
        "<table class='sum'><tr><th>Group</th><th>Quote for</th><th>Filing</th><th>PDF page</th><th>Score</th></tr>",
    ]
    for i, r in enumerate(rows):
        cls = "ok" if r["found"] else "bad"
        out.append(
            f"<tr><td>{html.escape(r['group_name'])}</td><td><a href='#q{i}'>{html.escape(r['label'])}</a></td>"
            f"<td>{r['doc']}</td><td>{r['page']}</td><td class='{cls}'>{r['score']:.3f}</td></tr>"
        )
    out.append("</table>")
    group = None
    images: dict[tuple[str, int], str] = {}
    for i, r in enumerate(rows):
        if r["group_name"] != group:
            group = r["group_name"]
            out.append(f"<h2>{html.escape(group)}</h2>")
        key = (r["path"], r["page"])
        if key not in images:
            images[key] = base64.b64encode(page_png(r["path"], r["page"])).decode()
        cls = "ok" if r["found"] else "bad"
        text = _highlight(r["page_text"], *r["span"]) if "span" in r else html.escape(r.get("problem", ""))
        conf = f", OCR confidence {r['page_conf']}" if r.get("page_conf") is not None else ""
        out.append(
            f"<section class='card' id='q{i}'><div class='head'><b>{html.escape(r['label'])}</b>"
            f"<span class='meta'>{r['kind']} &middot; {r['doc']} filing &middot; PDF page {r['page']}{conf}</span>"
            f"<span class='score {cls}'>{r['score']:.3f} {'found' if r['found'] else 'NOT FOUND'}</span></div>"
            f"<div class='quote'>&ldquo;{html.escape(r['quote'])}&rdquo;</div>"
            f"<div class='body'><img loading='lazy' alt='PDF page {r['page']}' src='data:image/png;base64,{images[key]}'><pre>{text}</pre></div></section>"
        )
    out.append("</main></body></html>")
    return "".join(out)
