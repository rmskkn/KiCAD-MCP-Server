"""Unit tests for copy_routing_pattern's selection scoping.

Regression coverage for a bug where the net-based filter copied every
trace/via on any net the source footprints touch, not just the copper local
to the source group. Two transistor groups sharing GND would duplicate the
board's entire GND stitching network (hundreds of traces/vias) instead of
the handful of local segments actually belonging to the source footprints.
"""

from types import SimpleNamespace

import pcbnew
import pytest
from commands.routing import RoutingCommands

pytestmark = pytest.mark.unit


def _mm(value):
    return int(round(value * 1_000_000))


@pytest.fixture(autouse=True)
def via_marker():
    """Pin the via type marker, then put the pcbnew stub back."""
    previous = pcbnew.PCB_VIA_T
    pcbnew.PCB_VIA_T = "VIA"
    yield
    pcbnew.PCB_VIA_T = previous


def _pad(net, x, y):
    return SimpleNamespace(
        GetNetname=lambda: net, GetPosition=lambda: SimpleNamespace(x=_mm(x), y=_mm(y))
    )


def _footprint(ref, x, y, pads):
    return SimpleNamespace(
        GetReference=lambda: ref,
        GetPosition=lambda: SimpleNamespace(x=_mm(x), y=_mm(y)),
        Pads=lambda: pads,
    )


def _track(net, sx, sy, ex, ey, layer=0, width=_mm(0.25)):
    return SimpleNamespace(
        Type=lambda: "TRACK",
        GetNetname=lambda: net,
        GetStart=lambda: SimpleNamespace(x=_mm(sx), y=_mm(sy)),
        GetEnd=lambda: SimpleNamespace(x=_mm(ex), y=_mm(ey)),
        GetLayer=lambda: layer,
        GetWidth=lambda: width,
    )


def _via(net, x, y, width=_mm(0.6), drill=_mm(0.3)):
    return SimpleNamespace(
        Type=lambda: "VIA",
        GetNetname=lambda: net,
        GetPosition=lambda: SimpleNamespace(x=_mm(x), y=_mm(y)),
        GetWidth=lambda: width,
        GetDrillValue=lambda: drill,
        GetViaType=lambda: "THROUGH",
    )


def _board(footprints, tracks):
    added = []
    return SimpleNamespace(
        GetFootprints=lambda: footprints,
        Tracks=lambda: tracks,
        Add=lambda item: added.append(item),
        _added=added,
    )


def test_shared_gnd_stitching_outside_source_group_is_not_copied():
    """Reproduces the reported bug: Q2/Q6 both touch GND, but the board-wide
    GND stitching network (vias/traces far from Q2) must not be duplicated.
    """
    q2 = _footprint("Q2", 10, 10, [_pad("GND", 10, 10), _pad("/Ch1/GATE", 10.5, 10)])
    q6 = _footprint("Q6", 50, 10, [_pad("GND", 50, 10), _pad("/Ch2/GATE", 50.5, 10)])

    # Local copper actually belonging to Q2's group (within a few mm).
    local_gnd_trace = _track("GND", 10, 10, 11, 10)
    local_gate_trace = _track("/Ch1/GATE", 10, 10, 10.5, 10)
    local_gnd_via = _via("GND", 10.2, 10.2)

    # Board-wide GND stitching far from Q2 — must be excluded even though it
    # is on a net Q2's pads touch.
    distant_gnd_via_1 = _via("GND", 60, 60)
    distant_gnd_via_2 = _via("GND", 5, 80)
    distant_gnd_trace = _track("GND", 70, 70, 75, 75)

    board = _board(
        [q2, q6],
        [
            local_gnd_trace,
            local_gate_trace,
            local_gnd_via,
            distant_gnd_via_1,
            distant_gnd_via_2,
            distant_gnd_trace,
        ],
    )

    result = RoutingCommands(board).copy_routing_pattern(
        {"sourceRefs": ["Q2"], "targetRefs": ["Q6"]}
    )

    assert result["success"] is True
    assert result["createdTraces"] == 2
    assert result["createdVias"] == 1
    assert result["filterMethod"] == "net-based + local bbox"
    # Only the three local items were added to the board.
    assert len(board._added) == 3


def test_local_net_copy_still_works_without_board_wide_fanout():
    """Sanity: a net that is genuinely local to the source group is still
    copied (the fix must not break ordinary same-net local copying)."""
    u1 = _footprint("U1", 0, 0, [_pad("/Local/SIG", 0, 0)])
    u2 = _footprint("U2", 20, 0, [_pad("/Local/SIG", 20, 0)])
    local_trace = _track("/Local/SIG", 0, 0, 1, 0)

    board = _board([u1, u2], [local_trace])

    result = RoutingCommands(board).copy_routing_pattern(
        {"sourceRefs": ["U1"], "targetRefs": ["U2"]}
    )

    assert result["success"] is True
    assert result["createdTraces"] == 1
    assert result["createdVias"] == 0


def test_geometric_fallback_when_pads_have_no_net():
    """Pads with no net assignment fall back to the bbox-only filter, and
    the local-bbox requirement still excludes unrelated distant copper."""
    u1 = _footprint("U1", 0, 0, [_pad("", 0, 0)])
    u2 = _footprint("U2", 20, 0, [_pad("", 20, 0)])
    local_trace = _track("SOMENET", 0, 0, 1, 0)
    distant_trace = _track("SOMENET", 100, 100, 101, 100)

    board = _board([u1, u2], [local_trace, distant_trace])

    result = RoutingCommands(board).copy_routing_pattern(
        {"sourceRefs": ["U1"], "targetRefs": ["U2"]}
    )

    assert result["success"] is True
    assert result["createdTraces"] == 1
    assert result["filterMethod"] == "geometric (pads have no nets)"


def test_missing_board_returns_error():
    result = RoutingCommands(None).copy_routing_pattern(
        {"sourceRefs": ["Q1"], "targetRefs": ["Q2"]}
    )
    assert result["success"] is False
    assert result["message"] == "No board is loaded"
