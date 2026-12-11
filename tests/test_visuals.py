import pytest

from conftest import requires_mmdr
from gnmcp import tools
from gnmcp.publish import pdf

FLOW = "```mermaid\nflowchart LR\n  A[Query] --> B[Retriever] --> C[LLM]\n```\n"


@requires_mmdr
def test_mermaid_block_becomes_inline_svg():
    html = pdf.markdown_to_html(FLOW, "T")
    assert '<figure class="diagram"><svg' in html and "flowchart LR" not in html


@requires_mmdr
def test_two_diagrams_do_not_share_ids():
    html = pdf.markdown_to_html(FLOW + "\n" + FLOW, "T")
    ids = [part.split('"')[0] for part in html.split(' id="')[1:]]
    assert ids and len(ids) == len(set(ids))


@requires_mmdr
def test_invalid_mermaid_names_the_diagram():
    with pytest.raises(pdf.PdfError, match="Mermaid diagram 1"):
        pdf.markdown_to_html("```mermaid\nnot a diagram ((\n```\n", "T")


def test_missing_mmdr_says_how_to_install(monkeypatch):
    monkeypatch.setattr(tools, "find", lambda *names, env=None: None)
    with pytest.raises(pdf.PdfError, match="brew install"):
        pdf.markdown_to_html(FLOW, "T")


def test_say_it_callout_has_default_title():
    html = pdf.markdown_to_html("::: sayit\nRAG grounds answers in **retrieved** text.\n:::\n", "T")
    assert '<div class="callout sayit">' in html and "Say it in 30 seconds" in html
    assert "<strong>retrieved</strong>" in html


def test_callout_custom_title_is_escaped():
    html = pdf.markdown_to_html("::: tip Use <evals> early\nbody\n:::\n", "T")
    assert '<div class="callout tip">' in html and "Use &lt;evals&gt; early" in html


def test_cards_hold_cards():
    md = ":::: cards\n::: card RAG\nfresh facts\n:::\n::: card Fine-tuning\nstyle, format\n:::\n::::\n"
    html = pdf.markdown_to_html(md, "T")
    assert '<div class="cards">' in html and html.count('<div class="card">') == 2


@requires_mmdr
def test_diagrams_use_the_page_font():
    html = pdf.markdown_to_html(FLOW, "T")
    figure = html[html.index('<figure class="diagram">'):html.index("</figure>")]
    assert "Helvetica Neue" in figure
