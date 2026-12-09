"""The documents and pages the gateway serves publicly."""
from __future__ import annotations

import html
import os
import re
from functools import lru_cache
from pathlib import Path

DOCS = {
    "readme": ("README.md", "The developer guide: what the graph is, the tools, the limits, the licence."),
    "quickstart": ("docs/quickstart-mcp.md", "Connect an MCP client or curl in two minutes."),
    "tools": ("docs/tools.md", "Every tool: what it is for, its arguments and its answer."),
    "cookbook": ("docs/cookbook.md", "Ten worked questions about learning from how Buffett thought."),
    "schema": ("docs/schema.md", "The item and link types, the fields and the ids."),
    "provenance": ("docs/provenance.md", "How the graph was made, and how to read the words behind a pointer."),
    "disclaimer": ("docs/disclaimer.md", "No affiliation, not investment advice, and how to cite."),
    "changelog": ("CHANGELOG.md", "What changed, version by version."),
    "llms": ("docs/llms.txt", "A short map of the gateway for language models."),
}
PAGES = {"privacy": "Privacy", "terms": "Terms of use"}


def _roots() -> list[Path]:
    roots = []
    if os.getenv("GATEWAY_DOCS_DIR"):
        roots.append(Path(os.environ["GATEWAY_DOCS_DIR"]))
    roots += [Path(__file__).resolve().parents[1], Path.cwd()]
    return roots


def _find(relative: str) -> str | None:
    for root in _roots():
        path = root / relative
        if path.is_file():
            return path.read_text(encoding="utf-8")
    return None


PLACEHOLDER_URL = "https://GATEWAY-NOT-DEPLOYED.invalid"


@lru_cache(maxsize=32)
def read(name: str) -> str | None:
    """A document, with the placeholder address replaced by GATEWAY_PUBLIC_URL once that is set."""
    from . import config

    entry = DOCS.get(name)
    text = _find(entry[0]) if entry else None
    if text is not None and config.PUBLIC_URL != PLACEHOLDER_URL:
        text = text.replace(PLACEHOLDER_URL, config.PUBLIC_URL)
    return text


def index_markdown(base_url: str) -> str:
    lines = ["# Buffett Legacy Open Knowledge Graph: documents", ""]
    for name, (_path, summary) in DOCS.items():
        url = f"{base_url}/llms.txt" if name == "llms" else f"{base_url}/docs/{name}"
        lines.append(f"- [{name}]({url}): {summary}")
    lines += ["", f"- [privacy]({base_url}/privacy)", f"- [terms]({base_url}/terms)"]
    return "\n".join(lines) + "\n"


def llms_full() -> str:
    parts = [read(n) for n in ("llms", "readme", "tools", "cookbook", "provenance", "disclaimer")]
    return "\n\n---\n\n".join(p for p in parts if p)


# --- pages (privacy, terms): a small Markdown to HTML step, enough for headings, lists and tables

def _inline(text: str) -> str:
    text = html.escape(text, quote=False)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", r'<a href="\2">\1</a>', text)
    return text


def markdown_to_html(md: str) -> str:
    md = re.sub(r"<!--.*?-->", "", md, flags=re.DOTALL)
    out: list[str] = []
    lines = md.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i].rstrip()
        if not line.strip():
            i += 1
            continue
        heading = re.match(r"^(#{1,3})\s+(.*)$", line)
        if heading:
            level = len(heading.group(1))
            out.append(f"<h{level}>{_inline(heading.group(2))}</h{level}>")
            i += 1
        elif line.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r"-{3,}", c) for c in cells):
                    rows.append(cells)
                i += 1
            body = "".join(
                "<tr>" + "".join(f"<{'th' if n == 0 else 'td'}>{_inline(c)}</{'th' if n == 0 else 'td'}>" for c in r) + "</tr>"
                for n, r in enumerate(rows))
            out.append(f"<table>{body}</table>")
        elif re.match(r"^\s*[-*]\s+", line):
            items = []
            while i < len(lines) and re.match(r"^\s*[-*]\s+", lines[i]):
                item = re.sub(r"^\s*[-*]\s+", "", lines[i])
                items.append(f"<li>{_inline(item)}</li>")
                i += 1
            out.append(f"<ul>{''.join(items)}</ul>")
        else:
            para = []
            while i < len(lines) and lines[i].strip() and not re.match(r"^(#|\||\s*[-*]\s)", lines[i]):
                para.append(lines[i].strip())
                i += 1
            out.append(f"<p>{_inline(' '.join(para))}</p>")
    return "\n".join(out)


_CSS = ("body{font:17px/1.6 Georgia,serif;max-width:720px;margin:48px auto;padding:0 20px;color:#22201c;"
        "background:#fbf8f1}h1,h2,h3{font-family:system-ui,sans-serif;line-height:1.25}a{color:#7a4b12}"
        "code{background:#efe9da;padding:1px 5px;border-radius:4px}table{border-collapse:collapse}"
        "td,th{border:1px solid #d9d0bb;padding:6px 10px;text-align:left}footer{margin-top:48px;font-size:14px}")


def page_html(name: str) -> str | None:
    if name not in PAGES:
        return None
    md = _find(f"pages/{name}.md")
    if md is None:
        return None
    return (f"<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' "
            f"content='width=device-width,initial-scale=1'><title>{PAGES[name]} | Buffett Legacy Open Knowledge Graph"
            f"</title><style>{_CSS}</style></head><body>{markdown_to_html(md)}<footer><a href='/privacy'>Privacy</a> "
            f"&middot; <a href='/terms'>Terms</a> &middot; <a href='/docs'>Documents</a></footer></body></html>")
