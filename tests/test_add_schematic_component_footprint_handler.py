"""add_schematic_component's MCP-level `footprint` param, and library-default
inheritance when it is omitted, end to end through the handler (not just the
DynamicSymbolLoader unit level covered by test_symbol_footprint_inherit.py).
"""

import re
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "python"))

pytestmark = pytest.mark.unit

TEMPLATES_DIR = Path(__file__).parent.parent / "python" / "templates"
EMPTY_SCH = TEMPLATES_DIR / "empty.kicad_sch"


def _call(params: dict) -> dict:
    from kicad_interface import KiCADInterface

    return KiCADInterface()._handle_add_schematic_component(params)


def _placed_footprint(text: str, reference: str) -> str:
    m = re.search(r"\(symbol\s*\(lib_id", text)
    assert m is not None
    # Walk forward from each placed-instance start to find the one carrying
    # this reference (more than one component may be placed).
    for start in [mm.start() for mm in re.finditer(r"\(symbol\s*\(lib_id", text)]:
        depth = 0
        i = start
        while i < len(text):
            if text[i] == "(":
                depth += 1
            elif text[i] == ")":
                depth -= 1
                if depth == 0:
                    break
            i += 1
        block = text[start : i + 1]
        if f'(property "Reference" "{reference}"' in block:
            fp = re.search(r'\(property "Footprint" "([^"]*)"', block)
            return fp.group(1) if fp else ""
    raise AssertionError(f"no placed instance with reference {reference}")


def test_handler_footprint_param_is_written(tmp_path: Any) -> None:
    sch = tmp_path / "test.kicad_sch"
    shutil.copy(EMPTY_SCH, sch)
    result = _call(
        {
            "schematicPath": str(sch),
            "component": {
                "library": "Device",
                "type": "R",
                "reference": "R1",
                "value": "1k",
                "footprint": "Resistor_SMD:R_0603_1608Metric",
                "x": 10,
                "y": 10,
            },
        }
    )
    assert result["success"] is True, result
    text = sch.read_text(encoding="utf-8")
    assert _placed_footprint(text, "R1") == "Resistor_SMD:R_0603_1608Metric"


def test_handler_omitted_footprint_inherits_library_default(tmp_path: Any) -> None:
    """No footprint passed -> the library symbol's own default is copied,
    the same way KiCad itself does on placement (#300)."""
    from commands.dynamic_symbol_loader import DynamicSymbolLoader

    sch = tmp_path / "test.kicad_sch"
    shutil.copy(EMPTY_SCH, sch)

    # Seed a project-local library whose symbol carries a non-empty default
    # Footprint, so the test does not depend on any particular KiCad-shipped
    # library layout.
    lib_name = "MyLib"
    (tmp_path / f"{lib_name}.kicad_sym").write_text(
        '(kicad_symbol_lib (version 20231120) (generator "test")\n'
        '  (symbol "MyPart" (pin_numbers hide) (pin_names hide)\n'
        '    (property "Reference" "U" (at 0 -6.35 0)\n'
        "      (effects (font (size 1.27 1.27)))\n"
        "    )\n"
        '    (property "Value" "MyPart" (at 0 -3.81 0) (effects (font (size 1.27 1.27))))\n'
        '    (property "Footprint" "Package_DIP:DIP-16_W7.62mm" (at 0 0 0)'
        " (effects (font (size 1.27 1.27)) (hide yes)))\n"
        '    (property "Datasheet" "" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))\n'
        "  )\n"
        ")\n",
        encoding="utf-8",
    )
    lib_file = tmp_path / f"{lib_name}.kicad_sym"
    (tmp_path / "sym-lib-table").write_text(
        "(sym_lib_table\n"
        f'  (lib (name "{lib_name}")(type "KiCad")(uri "{lib_file}")(options "")(descr ""))\n'
        ")\n",
        encoding="utf-8",
    )
    DynamicSymbolLoader.clear_library_caches()

    result = _call(
        {
            "schematicPath": str(sch),
            "component": {
                "library": lib_name,
                "type": "MyPart",
                "reference": "U1",
                "value": "MyPart",
                # no "footprint" key at all
                "x": 10,
                "y": 10,
            },
        }
    )
    assert result["success"] is True, result
    text = sch.read_text(encoding="utf-8")
    assert _placed_footprint(text, "U1") == "Package_DIP:DIP-16_W7.62mm"
