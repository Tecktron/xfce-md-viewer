"""AsciiDoc: Asciidoctor's page cut down to header/content/footnotes, math marked up.

Most tests feed hand-written pages shaped like Asciidoctor's output, so they need
no Asciidoctor. The end-to-end tests at the bottom run it when it is installed
(CI installs Ubuntu 24.04's, the minimum supported version).
"""

import subprocess

import pytest

from md_viewer import asciidoc
from md_viewer.asciidoc import asciidoctor_available, page_body, render_asciidoc, run_asciidoctor
from md_viewer.flavors import RenderError

MATHJAX = '<script type="text/x-mathjax-config">\nMathJax.Hub.Config({});\n</script>\n'
MATHJAX_LOADER = '<script src="https://cdnjs.cloudflare.com/ajax/libs/mathjax/2.7.9/MathJax.js"></script>\n'


def page(content: str, *, stem: bool = False, header: str = "<h1>Title</h1>", extra: str = "") -> str:
    """A full page laid out like Asciidoctor's (stylesheet off, no footer)."""
    scripts = MATHJAX + MATHJAX_LOADER if stem else ""
    return (
        '<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="UTF-8">\n<title>Title</title>\n'
        "<style>p { color: red; }</style>\n</head>\n"
        f'<body class="article">\n<div id="header">\n{header}\n</div>\n'
        f'<div id="content">\n{content}\n</div>\n{extra}{scripts}</body>\n</html>\n'
    )


# ----------------------------------------------------------------------
# Which parts of the page are kept
# ----------------------------------------------------------------------


def test_keeps_header_content_and_footnotes_only():
    footnotes = '<div id="footnotes">\n<hr>\n<div class="footnote" id="_footnotedef_1">1. Note</div>\n</div>\n'
    footer = '<div id="footer">\n<div id="footer-text">Last updated</div>\n</div>\n'
    body = page("<p>Hello</p>", extra=footnotes + footer)
    out = page_body(body)
    assert '<div id="header">\n<h1>Title</h1>\n</div>' in out
    assert '<div id="content">\n<p>Hello</p>\n</div>' in out
    assert '<div class="footnote" id="_footnotedef_1">1. Note</div>' in out
    assert "<hr>" in out
    assert "footer" not in out
    assert "<title>" not in out
    assert "color: red" not in out  # <head> styles are dropped


def test_author_and_revision_line_kept():
    details = (
        '<h1>Title</h1>\n<div class="details">\n<span id="author" class="author">Ada Lovelace</span><br>\n'
        '<span id="revnumber">version 1.2,</span>\n<span id="revdate">2026-12-02</span>\n</div>'
    )
    out = page_body(page("<p>x</p>", header=details))
    assert '<span id="author" class="author">Ada Lovelace</span><br>' in out
    assert '<span id="revdate">2026-12-02</span>' in out


def test_mathjax_scripts_are_dropped():
    out = page_body(page("<p>x</p>", stem=True))
    assert "<script" not in out
    assert "MathJax" not in out


def test_tags_and_attributes_copied_verbatim():
    content = '<div class="admonitionblock note"><table><tr><td class="icon"><div class="title">Note</div></td></tr></table></div>'
    assert content in page_body(page(content))


def test_text_stays_escaped():
    out = page_body(page("<p>a &lt;b&gt; &amp; c</p>"))
    assert "<p>a &lt;b&gt; &amp; c</p>" in out


def test_comments_kept():
    assert "<!-- note -->" in page_body(page("<!-- note --><p>x</p>"))


def test_passthrough_script_and_style_content_kept_raw():
    # Raw HTML from a passthrough block: kept, like raw HTML in Markdown (the CSP blocks scripts).
    content = "<style>a > b { color: red; }</style><script>if (a < b) {}</script>"
    out = page_body(page(content))
    assert "<style>a > b { color: red; }</style>" in out
    assert "<script>if (a < b) {}</script>" in out


def test_void_and_stray_end_tags_do_not_end_the_section_early():
    out = page_body(page("<p>a<br>b<img src=x.png></span>c</p><p>after</p>"))
    assert "<p>after</p>" in out
    assert out.rstrip().endswith("</div>")


# ----------------------------------------------------------------------
# Math
# ----------------------------------------------------------------------


def test_no_math_without_stem():
    out = page_body(page(r"<p>\(x^2\) and \$sqrt(x)\$</p>"))
    assert "math" not in out
    assert r"\(x^2\) and \$sqrt(x)\$" in out


def test_latexmath_inline_and_display():
    out = page_body(page(r"<p>\(x^2\)</p><div class=stemblock><div class=content>\[\sum_i i\]</div></div>", stem=True))
    assert '<span class="math inline" data-notation="latexmath">x^2</span>' in out
    assert r'<span class="math display" data-notation="latexmath">\sum_i i</span>' in out


def test_asciimath_inline_and_in_stem_block():
    content = r'<p>A \$sqrt(x)\$.</p><div class="stemblock"><div class="content">\$sum_(i=1)^n i\$</div></div>'
    out = page_body(page(content, stem=True))
    assert '<p>A <span class="math inline" data-notation="asciimath">sqrt(x)</span>.</p>' in out
    assert '<span class="math display" data-notation="asciimath">sum_(i=1)^n i</span>' in out


def test_math_in_title():
    out = page_body(page("<p>x</p>", header=r"<h1>About \(x\)</h1>", stem=True))
    assert '<h1>About <span class="math inline" data-notation="latexmath">x</span></h1>' in out


def test_formula_is_escaped():
    out = page_body(page(r"<p>\(a &lt; b\)</p>", stem=True))
    assert '<span class="math inline" data-notation="latexmath">a &lt; b</span>' in out


@pytest.mark.parametrize("tag", ["pre", "code", "textarea"])
def test_no_math_in_code(tag):
    out = page_body(page(rf"<{tag}>re = /\(a\)/ and \$x\$</{tag}>", stem=True))
    assert "math" not in out
    assert rf"<{tag}>re = /\(a\)/ and \$x\$</{tag}>" in out


def test_no_math_in_code_nested_in_listing():
    out = page_body(page(r'<div class="listingblock"><pre class="highlight"><code>\(a\)</code></pre></div>', stem=True))
    assert "math" not in out


@pytest.mark.parametrize(
    ("css_class", "latex", "ascii"),
    [("nostem", False, False), ("nolatexmath", False, True), ("noasciimath", True, False)],
)
def test_ignore_classes(css_class, latex, ascii):
    out = page_body(page(rf'<div class="{css_class}"><p>\(a\) \$b\$</p></div>', stem=True))
    assert ('data-notation="latexmath"' in out) is latex
    assert ('data-notation="asciimath"' in out) is ascii


def test_several_formulas_in_one_text_node():
    out = page_body(page(r"<p>\(a\), \(b\) and \$c\$ end</p>", stem=True))
    assert out.count('class="math inline"') == 3
    assert " end</p>" in out


# ----------------------------------------------------------------------
# Running Asciidoctor (subprocess faked)
# ----------------------------------------------------------------------


class FakeRun:
    def __init__(self, returncode: int = 0, stdout: str = "<html></html>", stderr: str = ""):
        self.result = subprocess.CompletedProcess([], returncode, stdout, stderr)
        self.args: list[str] = []
        self.kwargs: dict = {}

    def __call__(self, args, **kwargs):
        self.args, self.kwargs = args, kwargs
        return self.result


@pytest.fixture
def fake_asciidoctor(monkeypatch):
    run = FakeRun()
    monkeypatch.setattr(asciidoc.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(asciidoc.subprocess, "run", run)
    return run


def test_safe_mode_and_base_dir_for_local_files(fake_asciidoctor, tmp_path):
    run_asciidoctor("= T", tmp_path)
    args = fake_asciidoctor.args
    assert args[:3] == ["/usr/bin/asciidoctor", "--safe-mode", "safe"]
    assert args[args.index("--base-dir") + 1] == str(tmp_path)
    assert fake_asciidoctor.kwargs["cwd"] == tmp_path
    assert fake_asciidoctor.kwargs["input"] == "= T"
    assert args[-3:] == ["--out-file", "-", "-"]


def test_secure_mode_without_a_local_directory(fake_asciidoctor):
    run_asciidoctor("= T", None)
    assert fake_asciidoctor.args[1:3] == ["--safe-mode", "secure"]
    assert "--base-dir" not in fake_asciidoctor.args


def test_forced_attributes(fake_asciidoctor):
    run_asciidoctor("= T", None)
    args = fake_asciidoctor.args
    attributes = {args[i + 1] for i, arg in enumerate(args) if arg == "--attribute"}
    assert attributes == {"stylesheet!", "nofooter", "icons!", "source-highlighter!", "relfilesuffix=.adoc"}


def test_missing_asciidoctor(monkeypatch):
    monkeypatch.setattr(asciidoc.shutil, "which", lambda _name: None)
    assert not asciidoctor_available()
    with pytest.raises(RenderError, match="not installed"):
        run_asciidoctor("= T", None)


def test_failure_reports_stderr(fake_asciidoctor):
    fake_asciidoctor.result = subprocess.CompletedProcess([], 1, "", "asciidoctor: FAILED: boom\n")
    with pytest.raises(RenderError, match="FAILED: boom"):
        run_asciidoctor("= T", None)


def test_failure_without_stderr(fake_asciidoctor):
    fake_asciidoctor.result = subprocess.CompletedProcess([], 2, "", "")
    with pytest.raises(RenderError, match="status 2"):
        run_asciidoctor("= T", None)


def test_warnings_do_not_fail(fake_asciidoctor):
    fake_asciidoctor.result = subprocess.CompletedProcess([], 0, "<html></html>", "asciidoctor: WARNING: x\n")
    assert run_asciidoctor("= T", None) == "<html></html>"


def test_timeout(monkeypatch):
    def timeout(*_args, **_kwargs):
        raise subprocess.TimeoutExpired("asciidoctor", 30)

    monkeypatch.setattr(asciidoc.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(asciidoc.subprocess, "run", timeout)
    with pytest.raises(RenderError, match="timed out"):
        run_asciidoctor("= T", None)


def test_cannot_start(monkeypatch):
    def missing(*_args, **_kwargs):
        raise FileNotFoundError("gone")

    monkeypatch.setattr(asciidoc.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(asciidoc.subprocess, "run", missing)
    with pytest.raises(RenderError, match="cannot run asciidoctor"):
        run_asciidoctor("= T", None)


# ----------------------------------------------------------------------
# End to end with the real Asciidoctor
# ----------------------------------------------------------------------

needs_asciidoctor = pytest.mark.skipif(not asciidoctor_available(), reason="asciidoctor not installed")

SAMPLE = r"""= Sample
Ada Lovelace <ada@example.com>
v1.2, 2026-12-02
:stem: latexmath
:icons: font
:source-highlighter: rouge

Inline stem:[x^2] and asciimath:[sqrt(x)]. See xref:other.adoc[the other one].

NOTE: Read this.

[source,ruby]
----
puts 1 # <1>
----
<1> Prints one.

[stem]
++++
\sum_i i
++++

----
re = /\(a\)/
----
"""


@needs_asciidoctor
def test_end_to_end(tmp_path):
    out = render_asciidoc(SAMPLE, tmp_path)
    assert "<h1>Sample</h1>" in out
    assert '<span id="author" class="author">Ada Lovelace</span>' in out
    assert '<span id="revnumber">version 1.2,</span>' in out
    assert '<span class="math inline" data-notation="latexmath">x^2</span>' in out
    assert '<span class="math inline" data-notation="asciimath">sqrt(x)</span>' in out
    assert r'<span class="math display" data-notation="latexmath">\sum_i i</span>' in out
    assert r"re = /\(a\)/" in out  # code stays code
    assert 'href="other.adoc"' in out  # relfilesuffix: links keep pointing at the .adoc
    assert '<div class="title">Note</div>' in out  # icons! beats the document's :icons: font
    assert '<b class="conum">(1)</b>' in out
    assert "rouge" not in out  # source-highlighter! beats the document's choice
    assert "<script" not in out
    assert 'id="footer"' not in out


@needs_asciidoctor
def test_includes_limited_to_the_document_directory(tmp_path):
    (tmp_path / "part.adoc").write_text("Included text.\n", encoding="utf-8")
    outside = tmp_path.parent / f"{tmp_path.name}-outside.adoc"
    outside.write_text("Secret text.\n", encoding="utf-8")
    try:
        out = render_asciidoc(f"include::part.adoc[]\n\ninclude::{outside}[]\n", tmp_path)
    finally:
        outside.unlink()
    assert "Included text." in out
    assert "Secret text." not in out


@needs_asciidoctor
def test_no_includes_without_a_directory(tmp_path, monkeypatch):
    (tmp_path / "part.adoc").write_text("Included text.\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)  # even a file next to the process stays unread
    out = render_asciidoc("include::part.adoc[]\n", None)
    assert "Included text." not in out
