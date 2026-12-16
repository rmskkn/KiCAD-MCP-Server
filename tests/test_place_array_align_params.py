"""place_component_array and align_components read every param their schemas declare.

Both tools advertised zod/JSON-RPC parameters the Python handler silently
ignored (#407): place_component_array's ``footprint``/``startX``/``startY``/
``startNumber``/``rowSpacing``/``columnSpacing``/``startReference`` and
align_components' ``alignmentType``/``direction``/``referenceComponent``.
These tests exercise the aliases and the new ``grid`` alignment mode
directly against the handler, mocking ``pcbnew`` the way neighbouring
``test_place_component_*`` tests do.
"""

import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "python"))

pytestmark = [pytest.mark.unit, pytest.mark.stub_pcbnew]

import pcbnew as _pcbnew_stub  # noqa: E402

FOOTPRINT = "Resistor_SMD:R_0805_2012Metric"


# --- place_component_array ---------------------------------------------------


def _array_place(params, monkeypatch):
    from commands.component import ComponentCommands

    board = MagicMock(name="board")
    board.GetLayerID.return_value = 0
    library_manager = MagicMock(name="library_manager")
    library_manager.find_footprint.return_value = (
        "/libs/Resistor_SMD.pretty",
        "R_0805_2012Metric",
    )
    library_manager.libraries = {"Resistor_SMD": "/libs/Resistor_SMD.pretty"}
    module = MagicMock(name="footprint")
    monkeypatch.setattr(_pcbnew_stub, "FootprintLoad", MagicMock(return_value=module))
    monkeypatch.setattr(_pcbnew_stub, "VECTOR2I", MagicMock(name="VECTOR2I"))
    monkeypatch.setattr(_pcbnew_stub, "F_Cu", 0, raising=False)
    monkeypatch.setattr(_pcbnew_stub, "B_Cu", 2, raising=False)
    commands = ComponentCommands(board=board, library_manager=library_manager)
    return commands.place_component_array(params), board, module


def test_footprint_startxy_and_spacing_aliases_place_a_grid(monkeypatch) -> None:
    result, board, _ = _array_place(
        {
            "footprint": FOOTPRINT,
            "startX": 10,
            "startY": 20,
            "rows": 2,
            "columns": 2,
            "rowSpacing": 5,
            "columnSpacing": 3,
        },
        monkeypatch,
    )

    assert result["success"] is True, result
    positions = [c["position"] for c in result["components"]]
    assert positions == [
        {"x": 10, "y": 20, "unit": "mm"},
        {"x": 13, "y": 20, "unit": "mm"},
        {"x": 10, "y": 25, "unit": "mm"},
        {"x": 13, "y": 25, "unit": "mm"},
    ]


def test_count_defaults_to_rows_times_columns(monkeypatch) -> None:
    result, board, _ = _array_place(
        {
            "footprint": FOOTPRINT,
            "startPosition": {"x": 0, "y": 0, "unit": "mm"},
            "rows": 2,
            "columns": 3,
            "spacingX": 1,
            "spacingY": 1,
        },
        monkeypatch,
    )

    assert result["success"] is True, result
    assert result["message"] == "Placed 6 components in grid pattern"
    assert len(result["components"]) == 6


def test_start_number_offsets_the_generated_reference(monkeypatch) -> None:
    result, board, module = _array_place(
        {
            "footprint": FOOTPRINT,
            "startPosition": {"x": 0, "y": 0, "unit": "mm"},
            "rows": 1,
            "columns": 3,
            "spacingX": 1,
            "spacingY": 1,
            "referencePrefix": "C",
            "startNumber": 5,
        },
        monkeypatch,
    )

    assert result["success"] is True, result
    references = [call.args[0] for call in module.SetReference.call_args_list]
    assert references == ["C5", "C6", "C7"]


def test_start_reference_packs_prefix_and_number(monkeypatch) -> None:
    result, board, module = _array_place(
        {
            "footprint": FOOTPRINT,
            "startPosition": {"x": 0, "y": 0, "unit": "mm"},
            "rows": 1,
            "columns": 2,
            "spacingX": 1,
            "spacingY": 1,
            "startReference": "R5",
        },
        monkeypatch,
    )

    assert result["success"] is True, result
    references = [call.args[0] for call in module.SetReference.call_args_list]
    assert references == ["R5", "R6"]


# --- align_components ---------------------------------------------------------


def _footprint_mock(x_nm, y_nm, reference):
    module = MagicMock(name=f"footprint:{reference}")
    module.GetPosition.return_value = MagicMock(x=x_nm, y=y_nm)
    module.GetReference.return_value = reference
    module.GetOrientation.return_value.AsDegrees.return_value = 0.0
    return module


def _align(params, modules, monkeypatch):
    from commands.component import ComponentCommands

    board = MagicMock(name="board")
    board.FindFootprintByReference.side_effect = lambda ref: modules.get(ref)
    monkeypatch.setattr(_pcbnew_stub, "VECTOR2I", lambda x, y: (x, y), raising=False)
    commands = ComponentCommands(board=board, library_manager=MagicMock())
    return commands.align_components(params), modules


@pytest.mark.parametrize("key", ["alignmentType", "direction"])
def test_alignment_type_and_direction_aliases_give_the_same_result(key, monkeypatch) -> None:
    modules = {
        "R1": _footprint_mock(0, 10_000_000, "R1"),
        "R2": _footprint_mock(5_000_000, 20_000_000, "R2"),
    }

    result, modules = _align({"references": ["R1", "R2"], key: "horizontal"}, modules, monkeypatch)

    assert result["success"] is True, result
    # Average of 10_000_000 and 20_000_000 is 15_000_000 (15 mm).
    modules["R1"].SetPosition.assert_called_once_with((0, 15_000_000))
    modules["R2"].SetPosition.assert_called_once_with((5_000_000, 15_000_000))


def test_reference_component_anchors_horizontal_alignment(monkeypatch) -> None:
    modules = {
        "ANCHOR": _footprint_mock(0, 10_000_000, "ANCHOR"),
        "R2": _footprint_mock(5_000_000, 20_000_000, "R2"),
    }

    result, modules = _align(
        {
            "references": ["ANCHOR", "R2"],
            "alignmentType": "horizontal",
            "referenceComponent": "ANCHOR",
        },
        modules,
        monkeypatch,
    )

    assert result["success"] is True, result
    # Anchored to ANCHOR's own Y (10_000_000), not the group average.
    modules["ANCHOR"].SetPosition.assert_called_once_with((0, 10_000_000))
    modules["R2"].SetPosition.assert_called_once_with((5_000_000, 10_000_000))


def test_grid_alignment_snaps_to_the_spacing_pitch_around_the_reference(monkeypatch) -> None:
    modules = {
        "ANCHOR": _footprint_mock(10_000_000, 20_000_000, "ANCHOR"),
        "TARGET": _footprint_mock(16_000_000, 21_000_000, "TARGET"),
    }

    result, modules = _align(
        {
            "references": ["ANCHOR", "TARGET"],
            "alignmentType": "grid",
            "spacing": 2.5,
            "referenceComponent": "ANCHOR",
        },
        modules,
        monkeypatch,
    )

    assert result["success"] is True, result
    # TARGET is (6_000_000, 1_000_000) nm from ANCHOR; snapped to the 2.5 mm
    # (2_500_000 nm) grid that is round(2.4)=2 steps in X, round(0.4)=0 in Y.
    modules["TARGET"].SetPosition.assert_called_once_with((15_000_000, 20_000_000))
    # ANCHOR is its own origin, so it is unaffected by the snap.
    modules["ANCHOR"].SetPosition.assert_called_once_with((10_000_000, 20_000_000))
