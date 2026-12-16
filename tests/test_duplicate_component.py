"""duplicate_component: newReference is optional, and the copy uses FOOTPRINT.Duplicate().

Two bugs reached users at once. First, both schemas (the zod schema in
src/tools/component.ts and python/schemas/tool_schemas.py after this fix)
mark ``newReference`` optional, but the handler used to require it
unconditionally and answered "reference and newReference are required" the
moment a caller followed the schema and omitted it. Second, on KiCad 10's
SWIG bindings the handler built the duplicate by hand with
``pcbnew.PAD(new_module); new_pad.Copy(pad)`` -- ``PAD.Copy()`` does not
exist in KiCad 10 (SWIG's PAD only exposes ``ClonePad()``), so every call
that got past the first bug crashed with "'PAD' object has no attribute
'Copy'".

The fix: when ``newReference`` is omitted, assign the next free number with
the source's reference prefix (the same rule KiCad's own annotator uses, via
``ReferenceAllocator`` -- already used for schematic instances). The copy
itself now goes through ``FOOTPRINT.Duplicate(False)``, which KiCad builds
and hands back with a fresh UUID, instead of a hand-rolled pad loop.

These tests run against the pcbnew stub; the real-board check (KiCad
10.0.8, SWIG) is done by hand before merging, as for #544.
"""

import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "python"))

pytestmark = [pytest.mark.unit, pytest.mark.stub_pcbnew]

import pcbnew as _pcbnew_stub  # noqa: E402


def _footprint(reference: str, value: str = "10k") -> MagicMock:
    fp = MagicMock(name=f"footprint:{reference}")
    fp.GetReference.return_value = reference
    fp.GetValue.return_value = value
    fp.GetFPIDAsString.return_value = "Resistor_SMD:R_0603_1608Metric"
    fp.GetLayer.return_value = 0
    pos = MagicMock(x=1_000_000, y=2_000_000)
    fp.GetPosition.return_value = pos
    angle = MagicMock()
    angle.AsDegrees.return_value = 0.0
    fp.GetOrientation.return_value = angle
    return fp


def _commands(board_footprints, source: MagicMock):
    from commands.component import ComponentCommands

    board = MagicMock(name="board")
    board.GetFootprints.return_value = board_footprints
    by_ref = {fp.GetReference.return_value: fp for fp in board_footprints}
    board.FindFootprintByReference.side_effect = lambda ref: by_ref.get(ref)
    board.GetLayerName.return_value = "F.Cu"

    cmd = ComponentCommands.__new__(ComponentCommands)
    cmd.board = board
    cmd.library_manager = MagicMock(name="library_manager")

    _pcbnew_stub.reset_mock()
    duplicate = _footprint("__ignored__")
    source.Duplicate.return_value = duplicate
    _pcbnew_stub.Cast_to_FOOTPRINT.side_effect = lambda item: item
    return cmd, board, duplicate


def test_omitted_new_reference_is_auto_assigned() -> None:
    r1 = _footprint("R1")
    r2 = _footprint("R2")
    cmd, board, duplicate = _commands([r1, r2], r1)

    result = cmd.duplicate_component({"reference": "R1"})

    assert result["success"] is True, result
    assert result["component"]["reference"] == "R3"
    r1.Duplicate.assert_called_once_with(False)
    duplicate.SetReference.assert_called_once_with("R3")
    board.Add.assert_called_once_with(duplicate)


def test_explicit_new_reference_is_used() -> None:
    r1 = _footprint("R1")
    cmd, board, duplicate = _commands([r1], r1)

    result = cmd.duplicate_component({"reference": "R1", "newReference": "R99"})

    assert result["success"] is True, result
    assert result["component"]["reference"] == "R99"
    duplicate.SetReference.assert_called_once_with("R99")


def test_does_not_call_pad_copy() -> None:
    """The KiCad-10 crash: PAD has no .Copy(). The handler must not call it."""
    r1 = _footprint("R1")
    cmd, _, _ = _commands([r1], r1)

    cmd.duplicate_component({"reference": "R1", "newReference": "R2"})

    _pcbnew_stub.PAD.assert_not_called()


def test_duplicate_uses_footprint_duplicate_not_manual_copy() -> None:
    r1 = _footprint("R1")
    cmd, _, duplicate = _commands([r1], r1)

    cmd.duplicate_component({"reference": "R1", "newReference": "R2"})

    r1.Duplicate.assert_called_once_with(False)
    _pcbnew_stub.Cast_to_FOOTPRINT.assert_called_once_with(duplicate)


def test_position_is_applied_in_mm() -> None:
    r1 = _footprint("R1")
    cmd, _, duplicate = _commands([r1], r1)

    cmd.duplicate_component(
        {"reference": "R1", "newReference": "R2", "position": {"x": 10.0, "y": 20.0, "unit": "mm"}}
    )

    duplicate.SetPosition.assert_called_once()
    (vec,) = duplicate.SetPosition.call_args.args
    _pcbnew_stub.VECTOR2I.assert_called_once_with(10_000_000, 20_000_000)


def test_default_offset_is_5mm_from_source() -> None:
    r1 = _footprint("R1")
    cmd, _, duplicate = _commands([r1], r1)

    cmd.duplicate_component({"reference": "R1", "newReference": "R2"})

    duplicate.SetPosition.assert_called_once()
    _pcbnew_stub.VECTOR2I.assert_called_once_with(1_000_000 + 5_000_000, 2_000_000)


def test_rotation_defaults_to_source_orientation() -> None:
    r1 = _footprint("R1")
    cmd, _, duplicate = _commands([r1], r1)

    cmd.duplicate_component({"reference": "R1", "newReference": "R2"})

    duplicate.SetOrientation.assert_called_once_with(r1.GetOrientation.return_value)


def test_missing_reference_is_refused() -> None:
    cmd, board, _ = _commands([], _footprint("R1"))

    result = cmd.duplicate_component({})

    assert result["success"] is False
    assert "reference" in result["errorDetails"]
    board.Add.assert_not_called()


def test_unknown_source_reference_is_refused() -> None:
    cmd, board, _ = _commands([_footprint("R1")], _footprint("R1"))

    result = cmd.duplicate_component({"reference": "R99"})

    assert result["success"] is False
    assert result["message"] == "Component not found"
    board.Add.assert_not_called()


def test_explicit_new_reference_already_in_use_is_refused() -> None:
    r1 = _footprint("R1")
    r2 = _footprint("R2")
    cmd, board, _ = _commands([r1, r2], r1)

    result = cmd.duplicate_component({"reference": "R1", "newReference": "R2"})

    assert result["success"] is False
    assert result["message"] == "Reference already exists"
    board.Add.assert_not_called()


def test_no_board_loaded() -> None:
    from commands.component import ComponentCommands

    cmd = ComponentCommands.__new__(ComponentCommands)
    cmd.board = None

    result = cmd.duplicate_component({"reference": "R1"})

    assert result["success"] is False
    assert result["message"] == "No board is loaded"


# --- offset / offsetX / offsetY / count / sourceReference -------------------


def test_source_reference_is_an_alias_of_reference() -> None:
    r1 = _footprint("R1")
    r2 = _footprint("R2")
    cmd, board, duplicate = _commands([r1, r2], r1)

    result = cmd.duplicate_component({"sourceReference": "R1"})

    assert result["success"] is True, result
    assert result["component"]["reference"] == "R3"


def test_conflicting_reference_and_source_reference_is_refused() -> None:
    r1 = _footprint("R1")
    r2 = _footprint("R2")
    cmd, board, _ = _commands([r1, r2], r1)

    result = cmd.duplicate_component({"reference": "R1", "sourceReference": "R2"})

    assert result["success"] is False
    assert "disagree" in result["errorDetails"]
    board.Add.assert_not_called()


def test_offset_object_places_copy_relative_to_source() -> None:
    r1 = _footprint("R1")
    cmd, _, duplicate = _commands([r1], r1)

    cmd.duplicate_component({"reference": "R1", "offset": {"x": 10.0, "y": -3.0}})

    _pcbnew_stub.VECTOR2I.assert_called_once_with(1_000_000 + 10_000_000, 2_000_000 - 3_000_000)


def test_offset_x_and_offset_y_place_copy_relative_to_source() -> None:
    r1 = _footprint("R1")
    cmd, _, duplicate = _commands([r1], r1)

    cmd.duplicate_component({"reference": "R1", "offsetX": 2.0, "offsetY": 4.0})

    _pcbnew_stub.VECTOR2I.assert_called_once_with(1_000_000 + 2_000_000, 2_000_000 + 4_000_000)


def test_offset_x_overrides_offset_object_x() -> None:
    r1 = _footprint("R1")
    cmd, _, duplicate = _commands([r1], r1)

    cmd.duplicate_component({"reference": "R1", "offset": {"x": 10.0, "y": 1.0}, "offsetX": 2.0})

    # offsetX (2mm) overrides offset.x (10mm); offset.y (1mm) is kept.
    _pcbnew_stub.VECTOR2I.assert_called_once_with(1_000_000 + 2_000_000, 2_000_000 + 1_000_000)


def test_count_creates_n_copies_stepping_by_offset() -> None:
    r1 = _footprint("R1")
    board = MagicMock(name="board")
    board.GetFootprints.return_value = [r1]
    created_so_far = [r1]
    board.FindFootprintByReference.side_effect = lambda ref: next(
        (fp for fp in created_so_far if fp.GetReference.return_value == ref), None
    )
    board.GetLayerName.return_value = "F.Cu"

    from commands.component import ComponentCommands

    cmd = ComponentCommands.__new__(ComponentCommands)
    cmd.board = board
    cmd.library_manager = MagicMock(name="library_manager")

    _pcbnew_stub.reset_mock()
    _pcbnew_stub.Cast_to_FOOTPRINT.side_effect = lambda item: item

    duplicates = [_footprint(f"__dup{i}__") for i in range(3)]
    r1.Duplicate.side_effect = duplicates

    def _add(fp):
        created_so_far.append(fp)

    board.Add.side_effect = _add

    result = cmd.duplicate_component({"reference": "R1", "offsetX": 5.0, "count": 3})

    assert result["success"] is True, result
    refs = [c["reference"] for c in result["components"]]
    assert refs == ["R2", "R3", "R4"]
    assert board.Add.call_count == 3
    calls = _pcbnew_stub.VECTOR2I.call_args_list
    assert [c.args for c in calls] == [
        (1_000_000 + 5_000_000 * 1, 2_000_000),
        (1_000_000 + 5_000_000 * 2, 2_000_000),
        (1_000_000 + 5_000_000 * 3, 2_000_000),
    ]


def test_new_reference_with_count_greater_than_one_is_refused() -> None:
    r1 = _footprint("R1")
    cmd, board, _ = _commands([r1], r1)

    result = cmd.duplicate_component({"reference": "R1", "newReference": "R9", "count": 3})

    assert result["success"] is False
    assert "count" in result["message"]
    board.Add.assert_not_called()


def test_position_with_count_greater_than_one_is_refused() -> None:
    r1 = _footprint("R1")
    cmd, board, _ = _commands([r1], r1)

    result = cmd.duplicate_component(
        {"reference": "R1", "position": {"x": 1.0, "y": 1.0}, "count": 3}
    )

    assert result["success"] is False
    assert "count" in result["errorDetails"]
    board.Add.assert_not_called()


def test_invalid_count_is_refused() -> None:
    r1 = _footprint("R1")
    cmd, board, _ = _commands([r1], r1)

    result = cmd.duplicate_component({"reference": "R1", "count": 0})

    assert result["success"] is False
    assert result["message"] == "Invalid count"
    board.Add.assert_not_called()
