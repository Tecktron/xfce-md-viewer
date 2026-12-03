"""Package metadata sanity checks (no GTK, no display)."""

import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

import md_viewer
from md_viewer.links import ASCIIDOC_EXTENSIONS

ROOT = Path(__file__).resolve().parent.parent


def test_version_is_semver():
    assert re.fullmatch(r"\d+\.\d+\.\d+", md_viewer.__version__)


def test_changelog_matches_version():
    # Native package (debian/source/format = 3.0 (native)): no Debian revision suffix.
    first_line = (ROOT / "debian" / "changelog").read_text().splitlines()[0]
    assert f"({md_viewer.__version__})" in first_line


def test_metainfo_lists_current_version():
    metainfo = (ROOT / "data" / f"{md_viewer.APP_ID}.metainfo.xml").read_text()
    assert f'<release version="{md_viewer.__version__}"' in metainfo


def test_man_page_lists_current_version():
    first_line = (ROOT / "data" / "md-viewer.1").read_text().splitlines()[0]
    assert f'"xfce-md-viewer {md_viewer.__version__}"' in first_line


_MIME_NS = {"mime": "http://www.freedesktop.org/standards/shared-mime-info"}


def test_asciidoc_mime_type_matches_the_viewer():
    """The installed MIME type, the .desktop association and the viewer's extensions agree."""
    mime_file = f"{md_viewer.APP_ID}.mime.xml"
    root = ET.parse(ROOT / "data" / mime_file).getroot()  # noqa: S314 — our own repo file
    (mime_type,) = root.findall("mime:mime-type", _MIME_NS)
    assert mime_type.get("type") == "text/x-asciidoc"
    globs = {glob.get("pattern") for glob in mime_type.findall("mime:glob", _MIME_NS)}
    assert globs == {f"*{extension}" for extension in ASCIIDOC_EXTENSIONS}

    desktop = (ROOT / "data" / f"{md_viewer.APP_ID}.desktop").read_text()
    (mime_line,) = [line for line in desktop.splitlines() if line.startswith("MimeType=")]
    assert "text/x-asciidoc" in mime_line.removeprefix("MimeType=").split(";")

    install = (ROOT / "debian" / "install").read_text().splitlines()
    assert f"data/{mime_file} usr/share/mime/packages/" in [" ".join(line.split()) for line in install]


def _deb_data_files() -> set[Path]:
    """Files the .deb installs from debian/install and debian/manpages (relative to /)."""
    entries = [line.split() for line in (ROOT / "debian" / "install").read_text().splitlines() if line.strip()]
    entries += [
        [page, f"usr/share/man/man{Path(page).suffix.removeprefix('.')}/"]
        for page in (ROOT / "debian" / "manpages").read_text().split()
    ]
    files: set[Path] = set()
    for source, destination in entries:
        matches = sorted(ROOT.glob(source))
        assert matches, f"debian/install source not found: {source}"
        for path in matches:
            target = Path(destination) / path.name
            if path.is_dir():
                files |= {target / item.relative_to(path) for item in path.rglob("*") if item.is_file()}
            else:
                files.add(target)
    return files


def test_make_install_installs_everything_the_deb_does(tmp_path):
    make = shutil.which("make")
    if make is None:
        pytest.skip("make not installed")
    subprocess.run(
        [make, "-s", "install", f"DESTDIR={tmp_path}", "PREFIX=/usr"], cwd=ROOT, check=True, capture_output=True
    )
    installed = {path.relative_to(tmp_path) for path in tmp_path.rglob("*") if path.is_file()}
    assert sorted(_deb_data_files() - installed) == []
