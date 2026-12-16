"""is_dirty / reload_board / discard_or_reload must speak IPC when IPC owns the live board.

is_dirty had no reliable way to know whether the live KiCad board has unsaved
changes (kipy exposes no such API), but it still labelled its answer
``_backend: "swig"`` even while get_backend_state reported ``backend: "ipc"``
for the same session, because the two neither command is in
IPC_CAPABLE_COMMANDS/IPC_DIRECT_COMMANDS, so the dispatcher's generic path
defaulted the backend label to "swig".

reload_board/discard_or_reload called pcbnew.LoadBoard (the SWIG path)
unconditionally, which on an IPC-owned board loaded a second, disconnected
copy into the server's own fallback and did nothing to the document open in
the KiCad GUI -- the live board kept its unsaved edits and the file-based
load commonly failed outright since no real SWIG BOARD exists for a
GUI-owned session.
"""

import sys
from pathlib import Path
from typing import Any, Dict, Optional
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "python"))

from kicad_interface import KiCADInterface  # noqa: E402

pytestmark = pytest.mark.unit


class _Backend:
    """Minimal double for kicad_api.ipc_backend.IPCBackend."""

    def __init__(self, open_board_path: Optional[str], connected: bool = True) -> None:
        self.open_board_path = open_board_path
        self.connected = connected
        self.revert_calls = 0
        self.revert_result: Dict[str, Any] = {
            "success": True,
            "message": "Board reverted to the last saved state",
        }
        self.revert_exception: Optional[Exception] = None

    def is_connected(self) -> bool:
        return self.connected

    def connect(self) -> bool:
        self.connected = True
        return True

    def get_open_board_path(self) -> Optional[str]:
        return self.open_board_path

    def revert_board(self) -> Dict[str, Any]:
        self.revert_calls += 1
        if self.revert_exception is not None:
            raise self.revert_exception
        return self.revert_result


_COMMAND_ATTRS = (
    "project_commands",
    "board_commands",
    "component_commands",
    "net_copper_commands",
    "routing_commands",
    "stackup_commands",
    "via_summary_commands",
    "design_rule_commands",
    "export_commands",
    "freerouting_commands",
)


def _iface(
    tmp_path: Path,
    *,
    session: Optional[str],
    connected: bool = True,
    use_ipc: bool = True,
    board_path: Optional[Path] = None,
) -> Any:
    board_path = board_path or (tmp_path / "proj.kicad_pcb")
    board_path.write_text("(kicad_pcb)")

    iface = KiCADInterface.__new__(KiCADInterface)
    iface.use_ipc = use_ipc
    iface.ipc_backend = _Backend(str(board_path), connected)
    iface.ipc_board_api = MagicMock()
    iface.board = None
    iface.session_backend = session
    iface.session_board_path = KiCADInterface._normalize_board_path(board_path) if session else None
    iface._board_disk_signature = None
    iface._current_project_path = None
    iface._last_auto_save_status = None
    iface._is_board_healthy = lambda *a, **k: True
    iface._auto_save_board = MagicMock(return_value={"saved": True})
    iface.reload_calls = []
    iface._safe_load_board = lambda path: iface.reload_calls.append(path) or MagicMock()
    for attr in _COMMAND_ATTRS:
        setattr(iface, attr, MagicMock())
    iface.command_routes = {
        "is_dirty": iface._handle_is_dirty,
        "reload_board": iface._handle_reload_board,
        "discard_or_reload": iface._handle_discard_or_reload,
    }
    return iface, board_path


# --- is_dirty reports the real backend -------------------------------------- #


def test_is_dirty_reports_ipc_backend_when_ipc_owns_the_board(tmp_path):
    iface, board_path = _iface(tmp_path, session="ipc")

    result = iface.handle_command("is_dirty", {})

    assert result["success"] is True
    assert result["_backend"] == "ipc"
    assert result["dirty"] is None
    assert result["dirtyReason"] == "Dirty state is unavailable for the live IPC-owned board"


def test_is_dirty_reports_swig_backend_when_swig_owns_the_board(tmp_path):
    iface, board_path = _iface(tmp_path, session="swig", use_ipc=False, connected=False)
    iface._board_disk_signature = ("x", "y")
    iface._disk_signature = lambda path: ("x", "y")

    result = iface.handle_command("is_dirty", {})

    assert result["success"] is True
    assert result["_backend"] == "swig"
    assert result["dirty"] is False


def test_is_dirty_backend_matches_get_backend_state(tmp_path):
    iface, board_path = _iface(tmp_path, session="ipc")

    dirty_result = iface.handle_command("is_dirty", {})
    state_result = iface._handle_get_backend_state({})

    assert dirty_result["_backend"] == state_result["backend"] == "ipc"
    assert dirty_result["dirty"] == state_result["dirty"]


# --- reload_board / discard_or_reload revert over IPC ----------------------- #


@pytest.mark.parametrize("command", ["reload_board", "discard_or_reload"])
def test_reload_reverts_the_live_board_via_ipc(tmp_path, command):
    iface, board_path = _iface(tmp_path, session="ipc")

    result = iface.handle_command(command, {})

    assert result["success"] is True, result
    assert result["_backend"] == "ipc"
    assert iface.ipc_backend.revert_calls == 1
    # The server's SWIG fallback copy is refreshed from disk so a later IPC
    # disconnect doesn't fall back to a stale pre-revert board.
    assert iface.reload_calls == [str(board_path)]


def test_reload_does_not_touch_a_board_ipc_does_not_own(tmp_path):
    iface, board_path = _iface(tmp_path, session="swig", use_ipc=False, connected=False)
    iface.board = MagicMock()
    iface.board.GetFileName.return_value = str(board_path)
    iface._safe_load_board = lambda path: iface.reload_calls.append(path) or MagicMock()

    result = iface.handle_command("reload_board", {"boardPath": str(board_path)})

    # Falls through to the ordinary file-based open path, never the IPC revert.
    assert iface.ipc_backend.revert_calls == 0
    assert result.get("_backend") != "ipc" or result["success"] is False


def test_reload_refuses_cleanly_when_ipc_is_unreachable(tmp_path):
    iface, board_path = _iface(tmp_path, session="ipc", connected=False)

    result = iface.handle_command("reload_board", {})

    assert result["success"] is False
    assert "IPC connection is not available" in result["message"]
    assert "File menu" in result["errorDetails"]
    assert result["_backend"] == "ipc"
    assert iface.reload_calls == []


def test_reload_surfaces_an_ipc_revert_failure(tmp_path):
    iface, board_path = _iface(tmp_path, session="ipc")
    iface.ipc_backend.revert_result = {
        "success": False,
        "message": "Failed to revert board",
        "errorDetails": "boom",
    }

    result = iface.handle_command("reload_board", {})

    assert result["success"] is False
    assert result["errorDetails"] == "boom"
    assert result["_backend"] == "ipc"
    assert iface.reload_calls == []


def test_reload_surfaces_an_ipc_exception_without_crashing(tmp_path):
    iface, board_path = _iface(tmp_path, session="ipc")
    iface.ipc_backend.revert_exception = RuntimeError("socket closed")

    result = iface.handle_command("reload_board", {})

    assert result["success"] is False
    assert "socket closed" in result["errorDetails"]
    assert result["_backend"] == "ipc"
