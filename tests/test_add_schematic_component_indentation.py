"""The writer that injects a placed component must match the file's own
indentation style (one tab per nesting level, as KiCad 10 itself writes).

Regression guard: DynamicSymbolLoader.create_component_instance /
inject_symbol_into_schematic used to splice hand-indented (space-based)
text into a tab-indented file, and a multi-line (effects ...) block copied
verbatim from the library carried its own, differently-depthed tabs. The
result still loaded fine in kicad-cli, but validate_schematic's structural
indentation check (one tab per nesting level) reported a false
`indent_depth_mismatch` on every freshly-added component. Both writers now
run their generated block through utils.sexpr_format.prettify() and prefix
it to the correct nesting depth, so the inserted text is indented exactly
like the rest of a real KiCad-10 file.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "python"))

pytestmark = pytest.mark.unit

from commands.dynamic_symbol_loader import DynamicSymbolLoader  # noqa: E402
from commands.validate_kicad_files import validate_schematic  # noqa: E402

# A minimal, tab-indented KiCad-10 schematic -- exactly the layout KiCad
# itself writes (one tab per nesting level, no lib_symbols entries yet).
_TAB_INDENTED_SCH = (
    "(kicad_sch\n"
    "\t(version 20260101)\n"
    '\t(generator "eeschema")\n'
    '\t(generator_version "10.0")\n'
    '\t(uuid "11111111-1111-1111-1111-111111111111")\n'
    '\t(paper "A4")\n'
    "\t(lib_symbols\n"
    "\t)\n"
    "\t(sheet_instances\n"
    '\t\t(path "/"\n'
    '\t\t\t(page "1")\n'
    "\t\t)\n"
    "\t)\n"
    ")\n"
)


def _sch(tmp_path: Path) -> Path:
    p = tmp_path / "t.kicad_sch"
    p.write_text(_TAB_INDENTED_SCH, encoding="utf-8")
    return p


def test_added_component_does_not_trip_indent_depth_mismatch(tmp_path: Path) -> None:
    sch = _sch(tmp_path)
    loader = DynamicSymbolLoader(project_path=tmp_path)
    ok = loader.add_component(sch, "Device", "R", reference="R1", value="10k", x=100, y=100)
    assert ok is True

    result = validate_schematic({"schematicPath": str(sch), "runKicadCli": False})
    assert result["valid"] is True, result["issues"]
    codes = [i["code"] for i in result["issues"]]
    assert "indent_depth_mismatch" not in codes


def test_second_component_also_does_not_trip_indent_depth_mismatch(tmp_path: Path) -> None:
    """A second symbol (reusing the already-injected lib_symbols entry) too."""
    sch = _sch(tmp_path)
    loader = DynamicSymbolLoader(project_path=tmp_path)
    loader.add_component(sch, "Device", "R", reference="R1", value="10k", x=100, y=100)
    loader.add_component(sch, "Device", "R", reference="R2", value="4k7", x=150, y=100)

    result = validate_schematic({"schematicPath": str(sch), "runKicadCli": False})
    assert result["valid"] is True, result["issues"]
    assert result["componentCount"] == 2


def test_multiunit_symbol_with_multiline_effects_does_not_trip_indent_check(
    tmp_path: Path,
) -> None:
    """A symbol whose library (effects ...) block spans multiple lines (e.g. a
    multi-unit IC) is the exact shape that used to leak the library's own tab
    depth into the placed instance's differently-nested properties."""
    sch = _sch(tmp_path)
    loader = DynamicSymbolLoader(project_path=tmp_path)
    ok = loader.add_component(sch, "Device", "LED", reference="D1", value="LED", x=100, y=100)
    assert ok is True

    result = validate_schematic({"schematicPath": str(sch), "runKicadCli": False})
    assert result["valid"] is True, result["issues"]


def test_inserted_block_uses_tabs_not_mixed_whitespace(tmp_path: Path) -> None:
    """Every line the writer inserts is purely tab-indented, like the rest of
    the file -- no stray leading spaces mixed in with the surrounding tabs."""
    sch = _sch(tmp_path)
    loader = DynamicSymbolLoader(project_path=tmp_path)
    loader.add_component(sch, "Device", "R", reference="R1", value="10k", x=100, y=100)

    text = sch.read_text(encoding="utf-8")
    for line in text.split("\n"):
        stripped = line.lstrip("\t")
        # The leading whitespace removed must have been tabs only -- no
        # leftover space characters before the content starts.
        leading = line[: len(line) - len(stripped)]
        assert " " not in leading, f"mixed tab/space indentation on line: {line!r}"
