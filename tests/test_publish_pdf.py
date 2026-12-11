import pytest

from conftest import requires_pango
from gnmcp import pdfpage
from gnmcp.publish import pdf

pytestmark = requires_pango

MARKDOWN = """# Caching

| Strategy | Writes |
|---|---|
| Write-through | sync |

```python
cache.get(key)
```
"""


@pytest.fixture
def rendered(tmp_path):
    def render(markdown, title="Caching"):
        path = tmp_path / "out.pdf"
        path.write_bytes(pdf.markdown_to_pdf(markdown, title))
        return path
    return render


def test_pdf_has_title_and_table(rendered):
    text = pdfpage.text(rendered(MARKDOWN), 1)
    assert "Caching" in text and "Write-through" in text and "cache.get(key)" in text


def test_title_added_when_markdown_has_no_heading(rendered):
    text = pdfpage.text(rendered("Just a paragraph.", title="Rate limiting"), 1)
    assert text.index("Rate limiting") < text.index("Just a paragraph.")


def test_inline_svg_renders(rendered):
    svg = '<svg width="200" height="80"><rect width="200" height="80" fill="#ddd"/>' \
          '<text x="10" y="40">LB</text></svg>'
    assert rendered(f"# Diagram\n\n{svg}\n").stat().st_size > 0


def _image_count(path):
    import pypdfium2 as pdfium
    import pypdfium2.raw as raw

    doc = pdfium.PdfDocument(path)
    try:
        return len(list(doc[0].get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE])))
    finally:
        doc.close()


def test_only_inline_data_resources_are_loaded(rendered, tmp_path):
    from gnmcp.pdfpage import _png

    png = _png(b"\x00\x00\x00" * 4, 2, 2, 6, 3)
    (tmp_path / "local.png").write_bytes(png)
    data_url = "data:image/png;base64," + __import__("base64").b64encode(png).decode()
    md = f'<img src="{data_url}" width="20">\n\n<img src="file://{tmp_path}/local.png" width="20">\n'
    assert _image_count(rendered(md)) == 1
