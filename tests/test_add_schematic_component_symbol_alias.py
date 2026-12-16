"""list_libraries.search_paths and add_schematic_component.symbol (#407).

Both tool_schemas.py / zod schemas declared a parameter the Python handler
never read: add_schematic_component's JSON-RPC schema documents a flat call
shape (schematicPath, symbol, reference, value, footprint, x, y, ...) while
the handler only read a nested ``component`` dict; list_libraries' zod schema
declared ``search_paths`` and the handler ignored it entirely.
"""

import shutil
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "python"))

TEMPLATES_DIR = Path(__file__).parent.parent / "python" / "templates"
EMPTY_SCH = TEMPLATES_DIR / "empty.kicad_sch"


# ---------------------------------------------------------------------------
# add_schematic_component: flat `symbol` alias
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestAddSchematicComponentSymbolAlias:
    """The flat `symbol` call shape must build the same component as the
    nested `component` shape the TS tool sends, and the nested shape must
    keep working unchanged."""

    def _call_handler(self, params: dict) -> dict:
        from kicad_interface import KiCADInterface

        return KiCADInterface()._handle_add_schematic_component(params)

    def test_flat_symbol_form_places_the_component(self, tmp_path: Any) -> None:
        sch = tmp_path / "flat.kicad_sch"
        shutil.copy(EMPTY_SCH, sch)

        result = self._call_handler(
            {
                "schematicPath": str(sch),
                "symbol": "Device:R",
                "reference": "R1",
                "value": "10k",
                "footprint": "Resistor_SMD:R_0603_1608Metric",
                "x": 50,
                "y": 60,
                "unit": 1,
                "angle": 90,
                "mirrorY": True,
            }
        )

        assert result["success"] is True, result
        assert result["component_reference"] == "R1"
        assert result["symbol_source"] == "Device:R"
        text = sch.read_text(encoding="utf-8")
        assert '"Device:R"' in text
        assert '"R1"' in text
        assert "10k" in text

    def test_flat_and_nested_forms_place_an_equivalent_component(self, tmp_path: Any) -> None:
        """Same inputs via both call shapes must produce the same placement."""
        sch_flat = tmp_path / "flat.kicad_sch"
        sch_nested = tmp_path / "nested.kicad_sch"
        shutil.copy(EMPTY_SCH, sch_flat)
        shutil.copy(EMPTY_SCH, sch_nested)

        flat_result = self._call_handler(
            {
                "schematicPath": str(sch_flat),
                "symbol": "Device:R",
                "reference": "R2",
                "value": "1k",
                "x": 10,
                "y": 10,
            }
        )
        nested_result = self._call_handler(
            {
                "schematicPath": str(sch_nested),
                "component": {
                    "library": "Device",
                    "type": "R",
                    "reference": "R2",
                    "value": "1k",
                    "x": 10,
                    "y": 10,
                },
            }
        )

        assert flat_result["success"] is True, flat_result
        assert nested_result["success"] is True, nested_result
        assert flat_result["symbol_source"] == nested_result["symbol_source"] == "Device:R"
        assert flat_result["placed_at"] == nested_result["placed_at"]

    def test_nested_component_form_still_works(self, tmp_path: Any) -> None:
        """No `symbol` key at all: the handler must still use `component`."""
        sch = tmp_path / "nested_only.kicad_sch"
        shutil.copy(EMPTY_SCH, sch)

        result = self._call_handler(
            {
                "schematicPath": str(sch),
                "component": {
                    "library": "Device",
                    "type": "C",
                    "reference": "C1",
                    "value": "0.1uF",
                    "x": 20,
                    "y": 20,
                },
            }
        )

        assert result["success"] is True, result
        assert result["component_reference"] == "C1"
        assert result["symbol_source"] == "Device:C"
        assert '"Device:C"' in sch.read_text(encoding="utf-8")

    def test_flat_symbol_without_colon_is_an_error(self, tmp_path: Any) -> None:
        sch = tmp_path / "bad.kicad_sch"
        shutil.copy(EMPTY_SCH, sch)

        result = self._call_handler(
            {
                "schematicPath": str(sch),
                "symbol": "R",
                "reference": "R1",
                "x": 10,
                "y": 10,
            }
        )

        assert result["success"] is False
        assert "Library:SymbolName" in result["message"]
