"""tools/update_vendored.py: the AsciiMath ES-module → classic-script conversion (no network)."""

import importlib.util
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

# tools/ is not a package: load the script from its path (stdlib only, no side effects on import).
# It must be in sys.modules before it runs: @dataclass looks its module up there.
_spec = importlib.util.spec_from_file_location("update_vendored", ROOT / "tools" / "update_vendored.py")
assert _spec is not None
assert _spec.loader is not None
update_vendored = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = update_vendored
_spec.loader.exec_module(update_vendored)

convert = update_vendored._asciimath_classic_script

# Shaped like the end of upstream's dist/tex-img.js.
NAMED_EXPORTS = "export { translate, config as AMTconfig, AMTparseAMtoTeX, };\n"
OBJECT_EXPORT = "export const asciimathTexImg = {\n    translate,\n    AMTparseAMtoTeX,\n};\n"
DEFAULT_EXPORT = "export default asciimathTexImg;\n"
SOURCE_MAP = "//# sourceMappingURL=tex-img.js.map"
BODY = 'const inBrowser = typeof document !== "undefined";\nfunction AMTparseAMtoTeX(str) { return str; }\n'
MODULE = BODY + NAMED_EXPORTS + OBJECT_EXPORT + DEFAULT_EXPORT + SOURCE_MAP

_MODULE_SYNTAX = re.compile(r"^\s*(?:import|export)\b", re.MULTILINE)


def test_converts_module_to_classic_script():
    js = convert(MODULE)
    assert not _MODULE_SYNTAX.search(js)
    assert js.count("globalThis.asciimathTexImg = {") == 1
    assert "sourceMappingURL" not in js
    assert js.startswith(BODY)  # the converter's own code is untouched
    assert "    AMTparseAMtoTeX,\n};\n" in js  # the exported object's members are kept


def test_source_map_comment_is_optional():
    js = convert(BODY + NAMED_EXPORTS + OBJECT_EXPORT + DEFAULT_EXPORT)
    assert not _MODULE_SYNTAX.search(js)
    assert "globalThis.asciimathTexImg = {" in js


@pytest.mark.parametrize(
    "module",
    [
        pytest.param(BODY + OBJECT_EXPORT + DEFAULT_EXPORT, id="named-exports-missing"),
        pytest.param(BODY + NAMED_EXPORTS + OBJECT_EXPORT, id="default-export-missing"),
        pytest.param(BODY + NAMED_EXPORTS + DEFAULT_EXPORT, id="object-export-missing"),
        pytest.param(BODY + NAMED_EXPORTS + NAMED_EXPORTS + OBJECT_EXPORT + DEFAULT_EXPORT, id="pattern-twice"),
        pytest.param(BODY + NAMED_EXPORTS + OBJECT_EXPORT + OBJECT_EXPORT + DEFAULT_EXPORT, id="rewrite-twice"),
    ],
)
def test_upstream_change_fails_loudly(module):
    with pytest.raises(ValueError, match="asciimath"):
        convert(module)


@pytest.mark.parametrize(
    "extra",
    [
        pytest.param("export function newHelper() {}\n", id="new-export"),
        pytest.param('import { symbols } from "./symbols.js";\n', id="new-import"),
    ],
)
def test_leftover_module_syntax_fails(extra):
    with pytest.raises(ValueError, match="module syntax left"):
        convert(extra + MODULE)


def test_vendored_file_is_a_classic_script():
    js = (ROOT / "data" / "vendor" / "asciimath" / "asciimath-tex.js").read_text(encoding="utf-8")
    assert not _MODULE_SYNTAX.search(js)
    assert js.count("globalThis.asciimathTexImg = {") == 1
    assert "function AMTparseAMtoTeX" in js
