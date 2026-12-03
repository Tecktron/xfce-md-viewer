"""AsciiDoc documents: rendered by Asciidoctor (optional; Debian Suggests), then cut down.

Asciidoctor writes a complete HTML page. :func:`page_body` keeps only what the
viewer shows — the header (title plus the author / revision line), the content
and the footnotes — and turns Asciidoctor's math into the markup the page script
renders with KaTeX.

Asciidoctor leaves math as delimited text for MathJax: ``\\(…\\)`` / ``\\[…\\]`` for
latexmath and ``\\$…\\$`` for AsciiMath, and only adds its MathJax setup when the
document enables ``:stem:``. :func:`page_body` follows the same rules MathJax would,
so formulas appear exactly where Asciidoctor's own page would show them.

Pure (no GTK) so the rewrite is unit-testable.
"""

from __future__ import annotations

import html
import logging
import re
import shutil
import subprocess
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path

from .flavors import RenderError

_log = logging.getLogger(__name__)

ASCIIDOCTOR_TIMEOUT_SECONDS = 30

# Attributes given on the command line override the document's own.
_ATTRIBUTES = (
    "stylesheet!",  # the viewer's style applies, not Asciidoctor's
    "nofooter",  # no "Last updated" footer
    "icons!",  # admonition labels as text, callouts as plain numbers (no Font Awesome)
    "source-highlighter!",  # the viewer highlights code (no Rouge markup, no highlight.js from a CDN)
    "relfilesuffix=.adoc",  # links to other AsciiDoc files point at the .adoc, not a .html
)


def asciidoctor_available() -> bool:
    return shutil.which("asciidoctor") is not None


def run_asciidoctor(text: str, base_dir: Path | None) -> str:
    """Asciidoctor's full HTML page for *text*.

    *base_dir*: the document's directory; ``include::`` may read files below it.
    None (no local directory) disables includes altogether.
    """
    asciidoctor = shutil.which("asciidoctor")
    if asciidoctor is None:
        raise RenderError("asciidoctor is not installed")
    args = [asciidoctor, "--safe-mode", "safe" if base_dir is not None else "secure"]
    if base_dir is not None:
        args += ["--base-dir", str(base_dir)]
    for attribute in _ATTRIBUTES:
        args += ["--attribute", attribute]
    args += ["--out-file", "-", "-"]
    try:
        result = subprocess.run(
            args,
            input=text,
            capture_output=True,
            text=True,
            timeout=ASCIIDOCTOR_TIMEOUT_SECONDS,
            check=False,
            cwd=base_dir,
        )
    except subprocess.TimeoutExpired as exc:
        raise RenderError(f"asciidoctor timed out after {ASCIIDOCTOR_TIMEOUT_SECONDS}s") from exc
    except OSError as exc:
        raise RenderError(f"cannot run asciidoctor: {exc}") from exc
    if result.returncode != 0:
        raise RenderError(result.stderr.strip() or f"asciidoctor exited with status {result.returncode}")
    if result.stderr:
        _log.debug("asciidoctor: %s", result.stderr.strip())
    return result.stdout


def render_asciidoc(text: str, base_dir: Path | None) -> str:
    """Convert AsciiDoc *text* to the HTML body fragment the viewer shows."""
    return page_body(run_asciidoctor(text, base_dir))


# ----------------------------------------------------------------------
# Page rewrite
# ----------------------------------------------------------------------

# The <body> children worth showing; the rest (footer, MathJax scripts) is dropped.
_KEPT_SECTIONS = frozenset({"header", "content", "footnotes"})
_VOID_TAGS = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
)
# html.parser hands over these elements' contents unescaped; they are written back as-is.
_RAW_TEXT_TAGS = frozenset({"script", "style"})
# MathJax's default skipTags: math delimiters inside these stay text.
_NO_MATH_TAGS = frozenset({"script", "noscript", "style", "textarea", "pre", "code", "annotation", "annotation-xml"})
# Asciidoctor's MathJax setup: ignoreClass for each notation.
_NO_LATEX_CLASSES = frozenset({"nostem", "nolatexmath"})
_NO_ASCIIMATH_CLASSES = frozenset({"nostem", "noasciimath"})
_MATH_DELIMITERS_RE = re.compile(r"\\\((?P<inline>.+?)\\\)|\\\[(?P<display>.+?)\\\]|\\\$(?P<ascii>.+?)\\\$", re.DOTALL)


@dataclass(frozen=True)
class _Text:
    """A text node, held until the whole page is read (the MathJax setup comes last)."""

    data: str
    latex: bool  # \( \) and \[ \] count as math here
    asciimath: bool  # \$ \$ counts as math here
    in_stem_block: bool  # AsciiMath in a [stem] block is display math


def _math_span(notation: str, formula: str, display: bool) -> str:
    mode = "display" if display else "inline"
    return f'<span class="math {mode}" data-notation="{notation}">{html.escape(formula, quote=False)}</span>'


def _render_text(node: _Text, stem: bool) -> str:
    if not stem or not (node.latex or node.asciimath):
        return html.escape(node.data, quote=False)
    parts: list[str] = []
    position = 0
    for match in _MATH_DELIMITERS_RE.finditer(node.data):
        if match.group("ascii") is not None:
            if not node.asciimath:
                continue
            span = _math_span("asciimath", match.group("ascii"), node.in_stem_block)
        else:
            if not node.latex:
                continue
            display = match.group("display") is not None
            span = _math_span("latexmath", match.group("display" if display else "inline"), display)
        parts.append(html.escape(node.data[position : match.start()], quote=False))
        parts.append(span)
        position = match.end()
    parts.append(html.escape(node.data[position:], quote=False))
    return "".join(parts)


class _PageRewriter(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str | _Text] = []
        self.stem = False
        self._in_body = False
        self._keep = False  # inside one of the kept <body> children
        self._stack: list[tuple[str, frozenset[str]]] = []  # open elements below <body>: (tag, classes)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if not self._in_body:
            self._in_body = tag == "body"
            return
        attributes = dict(attrs)
        if not self._stack:  # a direct child of <body>
            self._keep = tag == "div" and attributes.get("id") in _KEPT_SECTIONS
            # Asciidoctor adds its MathJax setup only when the document enables :stem:.
            if tag == "script" and attributes.get("type") == "text/x-mathjax-config":
                self.stem = True
        if self._keep:
            self.out.append(self.get_starttag_text() or "")
        if tag not in _VOID_TAGS:
            self._stack.append((tag, frozenset((attributes.get("class") or "").split())))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._in_body and self._keep:
            self.out.append(self.get_starttag_text() or "")

    def handle_endtag(self, tag: str) -> None:
        if not self._in_body:
            return
        if tag == "body" and not self._stack:
            self._in_body = False
            return
        if self._keep:
            self.out.append(f"</{tag}>")
        # Lenient, like a browser: close up to the matching element; ignore a stray end tag.
        for depth in range(len(self._stack) - 1, -1, -1):
            if self._stack[depth][0] == tag:
                del self._stack[depth:]
                break
        if not self._stack:
            self._keep = False

    def handle_data(self, data: str) -> None:
        if not (self._in_body and self._keep):
            return
        if self._stack and self._stack[-1][0] in _RAW_TEXT_TAGS:
            self.out.append(data)
            return
        tags = {tag for tag, _classes in self._stack}
        classes = set().union(*(classes for _tag, classes in self._stack))
        math_allowed = not (tags & _NO_MATH_TAGS)
        self.out.append(
            _Text(
                data,
                latex=math_allowed and not (classes & _NO_LATEX_CLASSES),
                asciimath=math_allowed and not (classes & _NO_ASCIIMATH_CLASSES),
                in_stem_block="stemblock" in classes,
            )
        )

    def handle_comment(self, data: str) -> None:
        if self._in_body and self._keep:
            self.out.append(f"<!--{data}-->")


def page_body(page_html: str) -> str:
    """The parts of Asciidoctor's full page that the viewer shows, with math marked up."""
    rewriter = _PageRewriter()
    rewriter.feed(page_html)
    rewriter.close()
    return "".join(piece if isinstance(piece, str) else _render_text(piece, rewriter.stem) for piece in rewriter.out)
