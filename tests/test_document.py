"""Full-page assembly."""

import re
from pathlib import Path

from md_viewer import document
from md_viewer.document import (
    CONTENT_SECURITY_POLICY,
    REMOTE_IMAGES_POLICY,
    asciidoc_css,
    build_page,
    build_source_page,
    build_theme_preview,
    render_asciidoc_document,
    render_document,
)
from md_viewer.highlight import Themes, theme_colours


def test_page_structure():
    page = build_page("<p>hi</p>", "body{color:red}", "Doc")
    assert page.startswith("<!doctype html>")
    assert '<div class="markdown-body">\n<p>hi</p>' in page
    assert "<article" not in page  # classless styles (Simple.css) draw <article> as a card
    assert "body{color:red}" in page
    assert "<title>Doc</title>" in page


def test_csp_blocks_scripts_and_network():
    page = build_page("", "", "t")
    assert CONTENT_SECURITY_POLICY in page
    assert "default-src 'none'" in CONTENT_SECURITY_POLICY
    assert "script-src" not in CONTENT_SECURITY_POLICY
    assert "http" not in CONTENT_SECURITY_POLICY


def test_title_is_escaped():
    assert "<title>a &lt;b&gt;</title>" in build_page("", "", "a <b>")


def test_style_cannot_close_style_element():
    page = build_page("", "x{}</style><script>alert(1)</script>", "t")
    assert "</style><script>" not in page


def test_style_braces_survive_formatting():
    assert "a { b: c; }" in build_page("", "a { b: c; }", "t")


def test_scheme_selects_highlight_css():
    assert "prefers-color-scheme: dark" in build_page("", "", "t", "auto")
    assert "prefers-color-scheme: dark" not in build_page("", "", "t", "light")


def test_render_document_end_to_end():
    rendered = render_document("# Hi\n\n```python\nx = 1\n```\n", "gfm", "", "t")
    assert "Hi</h1>" in rendered.page
    assert 'class="highlight"' in rendered.page
    assert [h.id for h in rendered.headings] == ["hi"]
    assert not rendered.has_math
    assert not rendered.has_mermaid


def test_katex_css_only_when_math():
    plain = render_document("no math", "gfm", "", "t")
    math = render_document("Euler $e^{i\\pi}+1=0$", "gfm", "", "t")
    assert ".katex" not in plain.page
    assert math.has_math
    assert ".katex" in math.page
    assert "url(file://" in math.page  # fonts resolved to the bundled copies
    assert "url(fonts/" not in math.page


def test_csp_allows_local_fonts_only():
    assert "font-src file:;" in CONTENT_SECURITY_POLICY
    assert "font-src file:;" in REMOTE_IMAGES_POLICY


def test_mermaid_flag():
    assert render_document("```mermaid\ngraph TD; A-->B\n```\n", "gfm", "", "t").has_mermaid


def test_remote_images_opt_in():
    assert CONTENT_SECURITY_POLICY in build_page("", "", "t")
    page = build_page("", "", "t", allow_remote_images=True)
    assert REMOTE_IMAGES_POLICY in page
    assert "img-src file: data: https: http:" in REMOTE_IMAGES_POLICY


def test_remote_policy_still_blocks_scripts():
    assert "default-src 'none'" in REMOTE_IMAGES_POLICY
    assert "script-src" not in REMOTE_IMAGES_POLICY


def test_base_css_comes_before_style_css():
    page = build_page("", "MY-STYLE{}", "t")
    assert "task-list-item" in page
    assert page.index("task-list-item") < page.index("MY-STYLE")


def test_chosen_themes_reach_the_page():
    page = build_page("", "", "t", "light", themes=Themes("monokai", "fruity", custom=True))
    assert theme_colours("monokai")[0] in page


def test_source_page_shows_the_markdown_highlighted():
    page = build_source_page("# Hi <b>\n", "a <b>")
    assert page.startswith("<!doctype html>")
    assert CONTENT_SECURITY_POLICY in page
    assert "<title>a &lt;b&gt;</title>" in page
    assert '<pre class="highlight source"><code><span class="gh"># Hi &lt;b&gt;</span>' in page
    assert "markdown-body" not in page


def test_plain_source_page_shows_asciidoc_as_text():
    page = build_source_page("= Hi <b>\n# not a heading\n", "t", plain=True)
    assert '<pre class="highlight source"><code>= Hi &lt;b&gt;\n# not a heading\n</code></pre>' in page


def test_source_page_cannot_inject_markup():
    page = build_source_page("</code></pre><script>alert(1)</script>", "t")
    assert "<script>" not in page


def test_source_page_colour_scheme():
    assert '<meta name="color-scheme" content="dark">' in build_source_page("", "t", "dark")
    assert '<meta name="color-scheme" content="light dark">' in build_source_page("", "t", "auto")
    assert "prefers-color-scheme: dark" not in build_source_page("", "t", "light")


def test_theme_preview_shows_both_themes():
    page = build_theme_preview(Themes("monokai", "fruity", custom=True))
    assert CONTENT_SECURITY_POLICY in page
    assert page.count('<pre class="highlight">') == 2
    assert theme_colours("monokai")[0] in page
    assert theme_colours("fruity")[0] in page


def test_markdown_pages_have_no_asciidoc_css():
    assert asciidoc_css() not in render_document("# Hi", "gfm", "", "t").page


# Asciidoctor's page ids. The TOC (#toc / #toctitle) sits in the header or the content.
_ASCIIDOC_SCOPE_RE = re.compile(r"(?::where\()?#(?:header|content|footnotes|toc|toctitle)\b")
_CSS_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
_CSS_INNERMOST_RULE_RE = re.compile(r"([^{}]+)\{[^{}]*\}")  # inside @media too


def _selectors(selector_list: str) -> list[str]:
    """Split at top-level commas only (not those inside :is(…) / :where(…))."""
    selectors, depth, start = [], 0, 0
    for i, char in enumerate(selector_list):
        depth += {"(": 1, ")": -1}.get(char, 0)
        if char == "," and depth == 0:
            selectors.append(selector_list[start:i].strip())
            start = i + 1
    selectors.append(selector_list[start:].strip())
    return selectors


def test_asciidoc_css_rules_are_scoped_to_asciidoctor_ids():
    css = _CSS_COMMENT_RE.sub("", asciidoc_css())
    selectors = [s for m in _CSS_INNERMOST_RULE_RE.finditer(css) for s in _selectors(m.group(1))]
    assert len(selectors) > 50  # the rules were found at all
    assert [s for s in selectors if not _ASCIIDOC_SCOPE_RE.match(s)] == []


def test_asciidoc_document_assembly(monkeypatch):
    seen = {}

    def fake_render(text, base_dir):
        seen["args"] = (text, base_dir)
        return (
            '<div id="header"><h1>T</h1></div><div id="content">'
            '<p><span class="math inline" data-notation="asciimath">sqrt(x)</span></p>'
            '<pre class="highlight"><code class="language-python">x = 1</code></pre></div>'
        )

    monkeypatch.setattr(document, "render_asciidoc", fake_render)
    rendered = render_asciidoc_document("= T", Path("/docs"), "MY-STYLE{}", "t")
    assert seen["args"] == ("= T", Path("/docs"))
    page = rendered.page
    assert "AsciiDoc block styling" in page
    assert page.index("task-list-item") < page.index("AsciiDoc block styling") < page.index("MY-STYLE")
    assert '<span class="n">x</span>' in page  # highlighted
    assert '<h1 id="t">T</h1>' in page  # heading ids added
    assert rendered.headings[0].text == "T"
    assert rendered.has_math
    assert rendered.has_asciimath
    assert "katex" in page  # KaTeX CSS inlined for the math


def test_format_css_comes_before_style_css():
    page = build_page("", "MY-STYLE{}", "t", format_css="FORMAT-CSS{}")
    assert page.index("FORMAT-CSS") < page.index("MY-STYLE")
