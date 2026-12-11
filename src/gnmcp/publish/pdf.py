"""Markdown to PDF.

Markdown (CommonMark plus tables and inline HTML) becomes HTML with a print
stylesheet, then a PDF via WeasyPrint. Two extensions make visual notes easy
to write:

- ```mermaid fences are drawn as diagrams, offline, by mmdr;
- ::: blocks become styled boxes: callouts (tip, note, warning, sayit,
  takeaway) and layouts (cards/card, columns/column).
"""
from __future__ import annotations

import html
import os
import re
import subprocess
import sys
from importlib.resources import files

from markdown_it import MarkdownIt
from mdit_py_plugins.container import container_plugin

from .. import tools

_HOMEBREW_LIBS = ("/opt/homebrew/lib", "/usr/local/lib")

CALLOUTS = {"tip": "Tip", "note": "Note", "warning": "Watch out",
            "sayit": "Say it in 30 seconds", "takeaway": "Key takeaway"}
LAYOUTS = {"cards": "cards", "card": "card", "columns": "columns", "column": "column"}
MERMAID_TYPES = ("flowchart", "graph", "sequenceDiagram", "classDiagram", "stateDiagram",
                 "erDiagram", "journey", "gantt", "pie", "mindmap", "timeline", "quadrantChart",
                 "xychart", "block", "architecture", "gitGraph", "requirementDiagram", "C4",
                 "sankey", "packet", "kanban")


class PdfError(RuntimeError):
    pass


def _container_renderer(name: str):
    def render(self, tokens, idx, options, env):
        token = tokens[idx]
        if token.nesting == -1:
            return "</div>\n"
        title = token.info.strip()[len(name):].strip()
        if name in CALLOUTS:
            heading = html.escape(title or CALLOUTS[name])
            return f'<div class="callout {name}"><p class="callout-title">{heading}</p>\n'
        heading = f'<p class="{name}-title">{html.escape(title)}</p>\n' if title else ""
        return f'<div class="{LAYOUTS[name]}">{heading}'
    return render


def _mermaid_svg(source: str, number: int) -> str:
    first = next((line.strip() for line in source.splitlines()
                  if line.strip() and not line.strip().startswith("%%")), "")
    if not first.startswith(MERMAID_TYPES):
        raise PdfError(f"Mermaid diagram {number} starts with '{first[:40]}'; it must start with a "
                       "diagram type such as flowchart LR, sequenceDiagram or mindmap.")
    exe = tools.find("mmdr")
    if exe is None:
        raise PdfError("Mermaid diagrams need mmdr. Install it with: brew install 1jehuang/mmdr/mmdr")
    theme = files("gnmcp.publish").joinpath("mermaid.json")
    res = subprocess.run([exe, "-e", "svg", "-c", str(theme)], input=source,
                         capture_output=True, text=True, timeout=60)
    svg = res.stdout
    if res.returncode != 0 or "<svg" not in svg or "<text" not in svg:
        detail = res.stderr.strip().splitlines()[-1] if res.stderr.strip() else "nothing was drawn"
        raise PdfError(f"Mermaid diagram {number} could not be drawn: {detail}")
    # Every diagram uses the same marker ids; make them unique within the page.
    prefix = f"d{number}-"
    svg = re.sub(r'\bid="([^"]+)"', rf'id="{prefix}\1"', svg)
    svg = re.sub(r"url\(#([^)]+)\)", rf"url(#{prefix}\1)", svg)
    svg = re.sub(r'href="#([^"]+)"', rf'href="#{prefix}\1"', svg)
    return f'<figure class="diagram">{svg[svg.index("<svg"):]}</figure>\n'


def _parser(env: dict) -> MarkdownIt:
    md = MarkdownIt("commonmark", {"html": True}).enable(["table", "strikethrough"])
    for name in (*CALLOUTS, *LAYOUTS):
        md.use(container_plugin, name, render=_container_renderer(name))
    default_fence = md.renderer.rules["fence"]

    def fence(self, tokens, idx, options, env_):
        token = tokens[idx]
        if token.info.strip().lower() == "mermaid":
            env["diagrams"] = env.get("diagrams", 0) + 1
            return _mermaid_svg(token.content, env["diagrams"])
        return default_fence(tokens, idx, options, env_)

    md.add_render_rule("fence", fence)
    return md


def markdown_to_html(markdown: str, title: str) -> str:
    env: dict = {}
    body = _parser(env).render(markdown, env)
    if not markdown.lstrip().startswith("# "):
        body = f"<h1>{html.escape(title)}</h1>\n{body}"
    css = files(__package__).joinpath("style.css").read_text(encoding="utf-8")
    return (f'<!DOCTYPE html><html><head><meta charset="utf-8"><title>{html.escape(title)}</title>'
            f"<style>{css}</style></head><body>{body}</body></html>")


def _child_env() -> dict[str, str]:
    env = dict(os.environ)
    if sys.platform == "darwin":
        extra = [d for d in _HOMEBREW_LIBS if os.path.isdir(d)]
        current = env.get("DYLD_FALLBACK_LIBRARY_PATH")
        env["DYLD_FALLBACK_LIBRARY_PATH"] = ":".join(([current] if current else []) + extra)
    return env


def markdown_to_pdf(markdown: str, title: str) -> bytes:
    res = subprocess.run([sys.executable, "-m", "gnmcp.publish._weasy"],
                         input=markdown_to_html(markdown, title).encode("utf-8"),
                         capture_output=True, env=_child_env(), timeout=120)
    if res.returncode != 0 or not res.stdout.startswith(b"%PDF"):
        detail = res.stderr.decode("utf-8", "replace").strip().splitlines()
        hint = " Install Pango with: brew install pango" if "cannot load library" in res.stderr.decode(
            "utf-8", "replace") else ""
        raise PdfError(f"PDF rendering failed: {detail[-1] if detail else 'no output'}.{hint}")
    return res.stdout
