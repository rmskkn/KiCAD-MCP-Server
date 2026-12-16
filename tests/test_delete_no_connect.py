"""
Tests for delete_no_connect — the inverse of add_no_connect.

Before this tool existed, a no-connect flag placed by add_no_connect or
batch_add_no_connects could never be removed again: there was no
delete_no_connect, and delete_graphic only works on PCB footprints with a
board loaded in KiCad. A no-connect left on a pin that was later wired, or
on a pin whose component was deleted, stayed as a permanent
"Unconnected no connection flag" ERC warning.
"""

import sys
from pathlib import Path
from typing import Any

import pytest
import sexpdata

sys.path.insert(0, str(Path(__file__).parent.parent / "python"))

from commands.wire_manager import WireManager  # noqa: E402

TEMPLATE_SCH = Path(__file__).parent.parent / "python" / "templates" / "empty.kicad_sch"


def _make_test_schematic(tmp_path: Path, extra_block: str = "") -> Path:
    dest = tmp_path / "test.kicad_sch"
    src_content = TEMPLATE_SCH.read_text(encoding="utf-8")
    if extra_block:
        src_content = src_content.rstrip()
        if src_content.endswith(")"):
            src_content = src_content[:-1] + "\n" + extra_block + ")\n"
    dest.write_text(src_content, encoding="utf-8")
    return dest


def _no_connects(sch: Path):
    data = sexpdata.loads(sch.read_text(encoding="utf-8"))
    return [i for i in data if isinstance(i, list) and i and i[0] == sexpdata.Symbol("no_connect")]


@pytest.mark.unit
class TestWireManagerDeleteNoConnect:
    def test_add_then_delete_round_trip(self, tmp_path: Any) -> None:
        sch = _make_test_schematic(tmp_path)
        assert WireManager.add_no_connect(sch, [50.0, 50.0]) is True
        assert len(_no_connects(sch)) == 1

        assert WireManager.delete_no_connect(sch, [50.0, 50.0]) is True
        assert len(_no_connects(sch)) == 0

    def test_delete_missing_returns_false(self, tmp_path: Any) -> None:
        sch = _make_test_schematic(tmp_path)
        assert WireManager.delete_no_connect(sch, [12.3, 45.6]) is False

    def test_delete_only_removes_the_matched_flag(self, tmp_path: Any) -> None:
        sch = _make_test_schematic(tmp_path)
        WireManager.add_no_connect(sch, [50.0, 50.0])
        WireManager.add_no_connect(sch, [70.0, 70.0])
        assert len(_no_connects(sch)) == 2

        assert WireManager.delete_no_connect(sch, [50.0, 50.0]) is True
        remaining = _no_connects(sch)
        assert len(remaining) == 1
        at = next(
            p for p in remaining[0][1:] if isinstance(p, list) and p[0] == sexpdata.Symbol("at")
        )
        assert (float(at[1]), float(at[2])) == (70.0, 70.0)

    def test_tolerance_matches_near_position(self, tmp_path: Any) -> None:
        sch = _make_test_schematic(tmp_path)
        WireManager.add_no_connect(sch, [50.0, 50.0])
        # Within the default 0.5mm tolerance but not exact.
        assert WireManager.delete_no_connect(sch, [50.2, 49.9]) is True
        assert len(_no_connects(sch)) == 0


@pytest.mark.unit
class TestHandlerDeleteNoConnect:
    def _get_handler(self) -> Any:
        from kicad_interface import KiCADInterface

        iface = KiCADInterface.__new__(KiCADInterface)
        return iface._handle_delete_no_connect

    def test_delete_by_position(self, tmp_path: Any) -> None:
        sch = _make_test_schematic(tmp_path)
        WireManager.add_no_connect(sch, [50.0, 50.0])
        result = self._get_handler()({"schematicPath": str(sch), "position": [50.0, 50.0]})
        assert result["success"] is True
        assert len(_no_connects(sch)) == 0

    def test_missing_schematic_path_returns_failure(self, tmp_path: Any) -> None:
        result = self._get_handler()({"position": [50.0, 50.0]})
        assert result["success"] is False

    def test_no_position_or_pin_returns_failure(self, tmp_path: Any) -> None:
        sch = _make_test_schematic(tmp_path)
        result = self._get_handler()({"schematicPath": str(sch)})
        assert result["success"] is False

    def test_not_found_returns_failure(self, tmp_path: Any) -> None:
        sch = _make_test_schematic(tmp_path)
        result = self._get_handler()({"schematicPath": str(sch), "position": [1.0, 1.0]})
        assert result["success"] is False
