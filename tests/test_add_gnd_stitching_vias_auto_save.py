"""Regression test: add_gnd_stitching_vias did not persist to disk.

handle_command saves the loaded board after every command in
_BOARD_MUTATING_COMMANDS. add_gnd_stitching_vias was not in it, so a
dryRun:false call mutated the in-memory board (board.Add() per via) and
reported success, but the .kicad_pcb on disk was unchanged until an explicit
save_board/save_project — identical in shape to #222 (add_layer).

A second, independent bug made the dispatcher's own preview-skip guard
(``result.get("dryRun") is True`` in handle_command) ineffective for this
tool: the handler only put a ``dry_run`` key *inside* ``summary``, never a
top-level ``dryRun`` key, so a dryRun:true preview — once the command is
correctly registered as mutating — would have triggered a pointless
auto-save of the unchanged board on every call.
"""

import sys
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "python"))

pytestmark = pytest.mark.unit


def _make_iface(board: MagicMock) -> Any:
    with patch("kicad_interface.USE_IPC_BACKEND", False):
        from kicad_interface import KiCADInterface

        iface = KiCADInterface.__new__(KiCADInterface)
    iface.use_ipc = False
    iface.ipc_backend = None
    iface.ipc_board_api = None
    iface.board = board
    iface.session_backend = "swig"
    iface._board_disk_signature = None
    iface._auto_save_backup_keep = 5
    iface._current_project_path = None
    iface._last_auto_save_status = None
    iface._update_command_handlers = lambda: None
    return iface


def test_add_gnd_stitching_vias_is_a_board_mutating_command() -> None:
    from kicad_interface import KiCADInterface

    assert "add_gnd_stitching_vias" in KiCADInterface._BOARD_MUTATING_COMMANDS


def test_add_gnd_stitching_vias_through_handle_command_saves_the_board(
    tmp_path: Path,
) -> None:
    pcb = tmp_path / "p.kicad_pcb"
    pcb.write_text("(kicad_pcb ; before)\n")
    board = MagicMock(name="board")
    board.GetFileName.return_value = str(pcb)
    iface = _make_iface(board)
    iface._record_board_signature()
    iface.command_routes = {
        "add_gnd_stitching_vias": lambda params: {
            "success": True,
            "dryRun": False,
            "placed": [{"x": 1.0, "y": 1.0, "unit": "mm"}],
            "summary": {"placed_count": 1, "dry_run": False},
        }
    }

    with patch("kicad_interface.pcbnew") as mock_pcb:
        mock_pcb.SaveBoard.side_effect = lambda p, b: Path(p).write_text(
            "(kicad_pcb ; via added)\n"
        )
        result = iface.handle_command(
            "add_gnd_stitching_vias", {"strategies": ["grid"], "dryRun": False}
        )

    assert result["success"] is True
    mock_pcb.SaveBoard.assert_called_once()
    assert pcb.read_text() == "(kicad_pcb ; via added)\n"
    assert "autoSave" not in result  # only reported when the save did not happen


def test_dry_run_preview_does_not_trigger_a_pointless_save(tmp_path: Path) -> None:
    """A dryRun:true call must not overwrite the file, even once the command
    is registered as mutating — the top-level ``dryRun`` key on the result is
    what the dispatcher's preview-skip guard looks for."""
    pcb = tmp_path / "p.kicad_pcb"
    pcb.write_text("(kicad_pcb ; before)\n")
    board = MagicMock(name="board")
    board.GetFileName.return_value = str(pcb)
    iface = _make_iface(board)
    iface._record_board_signature()
    iface.command_routes = {
        "add_gnd_stitching_vias": lambda params: {
            "success": True,
            "dryRun": True,
            "placed": [{"x": 1.0, "y": 1.0, "unit": "mm"}],
            "summary": {"placed_count": 1, "dry_run": True},
        }
    }

    with patch("kicad_interface.pcbnew") as mock_pcb:
        result = iface.handle_command(
            "add_gnd_stitching_vias", {"strategies": ["grid"], "dryRun": True}
        )

    assert result["success"] is True
    mock_pcb.SaveBoard.assert_not_called()
    assert pcb.read_text() == "(kicad_pcb ; before)\n"
