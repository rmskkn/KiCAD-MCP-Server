"""
Tests for list_schematic_nets and list_schematic_labels on hierarchical designs.

Covers two bugs fixed together:
  - list_schematic_nets missed power-symbol nets (GND, +12V, ...) and reported
    a connected_pin_count that disagreed with the actual connections list,
    especially once a net's pins live on more than one sheet.
  - list_schematic_labels never returned hierarchical_label elements.

TestHierarchicalNets uses a tiny 2-sheet fixture (root + sub) with a resistor
on each sheet bridged by a shared hierarchical_label, plus a power symbol on
the root sheet, and exercises both the kicad-cli-backed path (skipped when
kicad-cli is not installed) and the built-in fallback walker.
"""

import sys
import textwrap
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "python"))

from utils.kicad_cli import resolve_kicad_cli  # noqa: E402

needs_cli = pytest.mark.skipif(
    resolve_kicad_cli() is None, reason="kicad-cli not installed on this machine"
)

# ---------------------------------------------------------------------------
# A minimal lib_symbols block: a 2-pin resistor and a 1-pin power symbol.
# TestLib:R pin layout (rotation = 0): pin "1" at (-1.27, 0), pin "2" at (1.27, 0).
# TestLib:PWR pin layout: pin "1" at (0, 0).
# ---------------------------------------------------------------------------

_LIB_SYMBOLS_BLOCK = textwrap.dedent("""\
      (lib_symbols
        (symbol "TestLib:R" (pin_numbers hide) (pin_names (offset 0)) (in_bom yes) (on_board yes)
          (property "Reference" "R" (at 0 0 0) (effects (font (size 1.27 1.27))))
          (property "Value" "R" (at 0 0 0) (effects (font (size 1.27 1.27))))
          (symbol "R_1_1"
            (pin passive line (at -1.27 0 0) (length 0)
              (name "~" (effects (font (size 1.27 1.27))))
              (number "1" (effects (font (size 1.27 1.27))))
            )
            (pin passive line (at 1.27 0 180) (length 0)
              (name "~" (effects (font (size 1.27 1.27))))
              (number "2" (effects (font (size 1.27 1.27))))
            )
          )
        )
        (symbol "TestLib:PWR" (power) (pin_numbers hide) (pin_names (offset 0)) (in_bom no) (on_board yes)
          (property "Reference" "#PWR" (at 0 0 0) (effects (font (size 1.27 1.27)) hide))
          (property "Value" "GND" (at 0 0 0) (effects (font (size 1.27 1.27))))
          (symbol "PWR_1_1"
            (pin power_in line (at 0 0 90) (length 0)
              (name "~" (effects (font (size 1.27 1.27))))
              (number "1" (effects (font (size 1.27 1.27))))
            )
          )
        )
      )
""")


def _symbol_block(
    ref: str, lib_id: str, x: float, y: float, value: str = "~", pins: int = 2
) -> str:
    uuid = f"00000000-0000-0000-0000-{abs(hash(ref)) % 10**12:012d}"
    pin_lines = "".join(
        f'    (pin "{n}" (uuid {uuid[:-1]}{chr(ord("a") + n - 1)}))\n' for n in range(1, pins + 1)
    )
    return (
        f'  (symbol (lib_id "{lib_id}") (at {x} {y} 0) (unit 1)\n'
        f"    (uuid {uuid})\n"
        f'    (property "Reference" "{ref}" (at {x} {y - 2.54} 0))\n'
        f'    (property "Value" "{value}" (at {x} {y + 2.54} 0))\n' + pin_lines + f"  )\n"
    )


def _wrap_sch(body: str) -> str:
    """Wrap *body* in the minimal envelope kicad-cli requires to load a sheet.

    The bare ``(kicad_sch (version ...) ...)`` shape used elsewhere in this
    file is accepted by sexpdata and kicad-skip but rejected outright by
    kicad-cli ("Failed to load schematic") without a uuid/paper/sheet_instances.
    """
    return (
        '(kicad_sch (version 20231120) (generator "KiCAD-MCP-Server")\n'
        "  (uuid 00000000-0000-0000-0000-00000000f00d)\n"
        '  (paper "A4")\n' + body + '  (sheet_instances\n    (path "/" (page "1"))\n  )\n' + ")\n"
    )


def _root_sch_text() -> str:
    """Root sheet: R1 (pin1 on a GND power symbol, pin2 on hier-label SIG)."""
    # R1 at (10, 10): pin1 abs = (8.73, 10); pin2 abs = (11.27, 10).
    body = (
        _LIB_SYMBOLS_BLOCK
        + _symbol_block("R1", "TestLib:R", 10.0, 10.0)
        + _symbol_block("#PWR01", "TestLib:PWR", 8.73, 10.0, value="GND", pins=1)
        + '  (hierarchical_label "SIG" (at 11.27 10.0 0)\n'
        + "    (effects (font (size 1.27 1.27)))\n"
        + "  )\n"
        + '  (sheet (at 50 50) (size 20 20) (uuid "00000000-0000-0000-0000-00000000aaaa")\n'
        + '    (property "Sheetname" "sub")\n'
        + '    (property "Sheetfile" "sub.kicad_sch")\n'
        + "  )\n"
    )
    return _wrap_sch(body)


def _sub_sch_text() -> str:
    """Sub-sheet: R2 (pin1 on the same hier-label SIG, bridging the net)."""
    # R2 at (10, 10): pin1 abs = (8.73, 10).
    body = (
        _LIB_SYMBOLS_BLOCK
        + _symbol_block("R2", "TestLib:R", 10.0, 10.0)
        + '  (hierarchical_label "SIG" (at 8.73 10.0 0)\n'
        + "    (effects (font (size 1.27 1.27)))\n"
        + "  )\n"
    )
    return _wrap_sch(body)


def _make_iface() -> Any:
    with patch("kicad_interface.USE_IPC_BACKEND", False):
        from kicad_interface import KiCADInterface

        return KiCADInterface.__new__(KiCADInterface)


@pytest.fixture()
def hier_project(tmp_path: Path) -> Path:
    """Write the 2-sheet fixture to disk and return the root sheet path."""
    root = tmp_path / "root.kicad_sch"
    sub = tmp_path / "sub.kicad_sch"
    root.write_text(_root_sch_text(), encoding="utf-8")
    sub.write_text(_sub_sch_text(), encoding="utf-8")
    return root


# ===========================================================================
# TestHierarchicalNetsBuiltinFallback — exercises the built-in walker
# directly by forcing kicad-cli "unavailable", independent of whether this
# machine has kicad-cli installed.
# ===========================================================================


@pytest.mark.unit
class TestHierarchicalNetsBuiltinFallback:
    def test_power_symbol_net_is_included(self, hier_project: Path) -> None:
        """GND never appears as a label, only as a #PWR-style symbol; it must
        still show up as a net (the root cause of the missing-power-nets bug)."""
        iface = _make_iface()
        with patch.object(iface, "_find_kicad_cli_static", return_value=None):
            result = iface._handle_list_schematic_nets({"schematicPath": str(hier_project)})

        assert result["success"] is True
        assert result["net_source"] == "built-in"
        names = {n["name"] for n in result["nets"]}
        assert "GND" in names

    def test_net_spans_both_sheets(self, hier_project: Path) -> None:
        """SIG is bridged by a hierarchical_label between root and sub-sheet;
        both pins must be found, not just the root sheet's."""
        iface = _make_iface()
        with patch.object(iface, "_find_kicad_cli_static", return_value=None):
            result = iface._handle_list_schematic_nets({"schematicPath": str(hier_project)})

        sig = next(n for n in result["nets"] if n["name"] == "SIG")
        refs = {c["component"] for c in sig["connections"]}
        assert refs == {"R1", "R2"}

    def test_connected_pin_count_matches_connections_length(self, hier_project: Path) -> None:
        """connected_pin_count must always equal len(connections); it used to
        be computed by a separate, root-sheet-only pin counter that could
        disagree with (and undercount relative to) the connections list."""
        iface = _make_iface()
        with patch.object(iface, "_find_kicad_cli_static", return_value=None):
            result = iface._handle_list_schematic_nets({"schematicPath": str(hier_project)})

        assert result["nets"], "expected at least one net"
        for net in result["nets"]:
            assert net["connected_pin_count"] == len(net["connections"])

        sig = next(n for n in result["nets"] if n["name"] == "SIG")
        assert sig["connected_pin_count"] == 2


# ===========================================================================
# TestHierarchicalNetsKicadCli — same fixture, exercised through the real
# kicad-cli-backed path (ground truth), skipped if kicad-cli is not
# installed on this machine.
# ===========================================================================


@pytest.mark.integration
@needs_cli
class TestHierarchicalNetsKicadCli:
    def test_kicad_cli_also_finds_both_nets_spanning_sheets(self, hier_project: Path) -> None:
        iface = _make_iface()
        result = iface._handle_list_schematic_nets({"schematicPath": str(hier_project)})

        assert result["success"] is True, result
        assert result["net_source"] == "kicad-cli"
        for net in result["nets"]:
            assert net["connected_pin_count"] == len(net["connections"])


# ===========================================================================
# TestListSchematicLabelsHierarchical — list_schematic_labels must return
# hierarchical_label elements and accept labelType="hierarchical".
# ===========================================================================


@pytest.mark.unit
class TestListSchematicLabelsHierarchical:
    def test_hierarchical_label_is_returned(self, hier_project: Path) -> None:
        iface = _make_iface()
        result = iface._handle_list_schematic_labels({"schematicPath": str(hier_project)})

        assert result["success"] is True
        hier = [lbl for lbl in result["labels"] if lbl["type"] == "hierarchical"]
        assert len(hier) == 1
        assert hier[0]["name"] == "SIG"
        assert hier[0]["position"]["x"] == pytest.approx(11.27)
        assert hier[0]["position"]["y"] == pytest.approx(10.0)

    def test_filter_by_hierarchical_label_type(self, hier_project: Path) -> None:
        iface = _make_iface()
        result = iface._handle_list_schematic_labels(
            {"schematicPath": str(hier_project), "labelType": "hierarchical"}
        )

        assert result["success"] is True
        assert result["count"] == 1
        assert result["labels"][0]["type"] == "hierarchical"

    def test_filter_by_net_name_matches_hierarchical_label(self, hier_project: Path) -> None:
        iface = _make_iface()
        result = iface._handle_list_schematic_labels(
            {"schematicPath": str(hier_project), "netName": "SIG"}
        )

        assert result["success"] is True
        assert result["count"] == 1
        assert result["labels"][0]["type"] == "hierarchical"

    def test_invalid_label_type_still_rejected(self, hier_project: Path) -> None:
        iface = _make_iface()
        result = iface._handle_list_schematic_labels(
            {"schematicPath": str(hier_project), "labelType": "bogus"}
        )

        assert result["success"] is False
        assert "hierarchical" in result["message"]
