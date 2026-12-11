"""Markdown to PDF.

Markdown (CommonMark plus tables, with inline HTML so diagrams can be SVG)
becomes HTML with a print stylesheet, then a PDF via WeasyPrint.
"""
from __future__ import annotations

import html
import os
import subprocess
import sys
from importlib.resources import files

from markdown_it import MarkdownIt

_md = MarkdownIt("commonmark", {"html": True}).enable(["table", "strikethrough"])
_HOMEBREW_LIBS = ("/opt/homebrew/lib", "/usr/local/lib")


class PdfError(RuntimeError):
    pass


def markdown_to_html(markdown: str, title: str) -> str:
    body = _md.render(markdown)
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
