"""
Cleanup tests for remove_hierarchical_sheet's deleteAttachedLabels option.

Before this option existed, removing a (sheet ...) block left everything
that had been wired to its sheet pins on the parent side dangling forever:
a no-connect flag on a sheet pin became a permanent "Unconnected no
connection flag" ERC warning, and a stub wire running from a sheet pin to a
label (the same shape connect_passthrough leaves on a deleted component)
stayed as an orphaned wire + floating label.
"""

import sys
from pathlib import Path
from typing import Any

import pytest
import sexpdata

sys.path.insert(0, str(Path(__file__).parent.parent / "python"))

from commands.schematic_hierarchy import SchematicHierarchyCommands  # noqa: E402

FONT = "(effects (font (size 1.27 1.27)))"

# A sheet with two pins: PIN_A at (100, 80), PIN_B at (110, 80).
PIN_A = (100.0, 80.0)
PIN_B = (110.0, 80.0)

SHEET_BLOCK = f"""\
  (sheet (at 95 75) (size 30 20) (stroke (width 0.1524) (type solid)) (fill (color 0 0 0 0.0000)) (uuid "55555555-5555-5555-5555-555555555555")
    (property "Sheetname" "Sub" (at 95 74 0) {FONT})
    (property "Sheetfile" "sub.kicad_sch" (at 95 96 0) {FONT})
    (pin "A" input
      (at {PIN_A[0]} {PIN_A[1]} 180)
      (uuid "66666666-6666-6666-6666-666666666666")
      {FONT}
    )
    (pin "B" input
      (at {PIN_B[0]} {PIN_B[1]} 180)
      (uuid "77777777-7777-7777-7777-777777777777")
      {FONT}
    )
    (instances (project "p" (path "/abcd-1234" (page "2"))))
  )
"""


def _no_connect_block(x: float, y: float) -> str:
    return f'  (no_connect (at {x} {y}) (uuid "88888888-8888-8888-8888-888888888888"))\n'


def _wire_block(x1: float, y1: float, x2: float, y2: float) -> str:
    return (
        f"  (wire (pts (xy {x1} {y1}) (xy {x2} {y2}))\n"
        "    (stroke (width 0) (type default))\n"
        '    (uuid "abababab-cdcd-efef-0101-232323232323")\n'
        "  )\n"
    )


def _label_block(text: str, x: float, y: float) -> str:
    return (
        f'  (label "{text}" (at {x} {y} 0)\n'
        "    (effects (font (size 1.27 1.27)) (justify left bottom))\n"
        '    (uuid "12121212-3434-5656-7878-909090909090")\n'
        "  )\n"
    )


def _make_parent(tmp_path: Path, extra_blocks: str) -> Path:
    parent = tmp_path / "top.kicad_sch"
    parent.write_text(
        '(kicad_sch (uuid "abcd-1234")\n'
        + SHEET_BLOCK
        + extra_blocks
        + '  (sheet_instances (path "/" (page "1")))\n'
        + ")\n"
    )
    return parent


def _cmds() -> SchematicHierarchyCommands:
    from kicad_interface import KiCADInterface

    iface = KiCADInterface.__new__(KiCADInterface)
    return SchematicHierarchyCommands(iface)


def _tags(path: Path, tag: str):
    data = sexpdata.loads(path.read_text(encoding="utf-8"))
    return [i for i in data if isinstance(i, list) and i and i[0] == sexpdata.Symbol(tag)]


@pytest.mark.unit
class TestRemoveHierarchicalSheetCleanup:
    def test_default_off_leaves_remnants(self, tmp_path: Any) -> None:
        extra = (
            _no_connect_block(*PIN_A) + _wire_block(*PIN_B, 130, 80) + _label_block("FOO", 130, 80)
        )
        parent = _make_parent(tmp_path, extra)
        r = _cmds().remove_hierarchical_sheet({"schematicPath": str(parent), "sheetName": "Sub"})
        assert r["success"] is True
        content = parent.read_text(encoding="utf-8")
        assert "(sheet " not in content  # sheet block itself is gone
        assert len(_tags(parent, "no_connect")) == 1
        assert len(_tags(parent, "wire")) == 1
        assert "FOO" in content

    def test_cleanup_removes_no_connect_wire_stub_and_label(self, tmp_path: Any) -> None:
        extra = (
            _no_connect_block(*PIN_A) + _wire_block(*PIN_B, 130, 80) + _label_block("FOO", 130, 80)
        )
        parent = _make_parent(tmp_path, extra)
        r = _cmds().remove_hierarchical_sheet(
            {"schematicPath": str(parent), "sheetName": "Sub", "deleteAttachedLabels": True}
        )
        assert r["success"] is True
        assert r["deleted_no_connect_count"] == 1
        assert r["deleted_wire_count"] == 1
        assert r["deleted_label_count"] == 1
        assert {d["text"] for d in r["deleted_labels"]} == {"FOO"}

        content = parent.read_text(encoding="utf-8")
        assert "(sheet " not in content
        assert len(_tags(parent, "no_connect")) == 0
        assert len(_tags(parent, "wire")) == 0
        assert "FOO" not in content

    def test_cleanup_keeps_wire_reaching_a_remaining_pin(self, tmp_path: Any) -> None:
        """A wire from a removed sheet pin to something still live (another
        sheet's pin, in this reduced case a remaining no_connect-free pin on
        a second sheet) must be left for the caller to bridge, not deleted."""
        # Second sheet whose pin C sits exactly where the stub from PIN_B ends,
        # so after sheet "Sub" is removed the far end is still a live anchor.
        second_sheet = f"""\
  (sheet (at 150 75) (size 10 10) (stroke (width 0.1524) (type solid)) (fill (color 0 0 0 0.0000)) (uuid "99999999-9999-9999-9999-999999999999")
    (property "Sheetname" "Other" (at 150 74 0) {FONT})
    (property "Sheetfile" "other.kicad_sch" (at 150 96 0) {FONT})
    (pin "C" input
      (at 130 80 180)
      (uuid "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
      {FONT}
    )
    (instances (project "p" (path "/abcd-1234" (page "3"))))
  )
"""
        extra = _wire_block(*PIN_B, 130, 80) + second_sheet
        parent = _make_parent(tmp_path, extra)
        r = _cmds().remove_hierarchical_sheet(
            {"schematicPath": str(parent), "sheetName": "Sub", "deleteAttachedLabels": True}
        )
        assert r["success"] is True
        assert r["deleted_wire_count"] == 0  # far end (130,80) is "Other"'s live pin C
        assert len(_tags(parent, "wire")) == 1
        assert "(sheet " in parent.read_text(encoding="utf-8")  # "Other" sheet still there

    def test_unknown_sheet_returns_failure(self, tmp_path: Any) -> None:
        parent = _make_parent(tmp_path, "")
        r = _cmds().remove_hierarchical_sheet(
            {
                "schematicPath": str(parent),
                "sheetName": "DoesNotExist",
                "deleteAttachedLabels": True,
            }
        )
        assert r["success"] is False
