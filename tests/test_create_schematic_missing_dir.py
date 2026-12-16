"""create_schematic must create its target directory if it doesn't exist yet.

Regression guard: SchematicManager.create_schematic used to call
shutil.copy()/open(..., "w") straight at `output_path` without ever creating
the parent directory, so a `path` pointing at a not-yet-existing stage or
sub-sheet directory failed with a bare FileNotFoundError (ENOENT) on the
.kicad_sch file rather than a clear "directory missing" message. Sibling
create_* tools (create_project, create_symbol, create_footprint) already
create their target directories; create_schematic was the outlier.
"""

import importlib.util
import os
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

# pcbnew and skip are only available inside KiCAD -- stub them so the
# schematic module can be imported in a plain Python environment.
sys.modules.setdefault("pcbnew", MagicMock())
sys.modules.setdefault("skip", MagicMock())

sys.path.insert(0, str(Path(__file__).parent.parent / "python"))

_spec = importlib.util.spec_from_file_location(
    "schematic_module",
    os.path.join(os.path.dirname(__file__), "..", "python", "commands", "schematic.py"),
)
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)
SchematicManager = _mod.SchematicManager

pytestmark = pytest.mark.unit


def test_create_schematic_creates_missing_nested_directory(tmp_path: Path) -> None:
    """A deeply nested, entirely absent directory tree is created on demand."""
    target_dir = tmp_path / "stage" / "sheets" / "power"
    assert not target_dir.exists()

    sch = SchematicManager.create_schematic("power", path=str(target_dir))

    output_path = target_dir / "power.kicad_sch"
    assert output_path.exists(), "create_schematic did not create the missing directory tree"
    assert sch is not None


def test_create_schematic_creates_missing_dir_for_full_sch_path(tmp_path: Path) -> None:
    """Same fix when `path` is itself a full .kicad_sch file path (#242 shape)."""
    target_dir = tmp_path / "substage"
    full_path = target_dir / "V4.kicad_sch"
    assert not target_dir.exists()

    SchematicManager.create_schematic("V4", path=str(full_path))

    assert full_path.exists()


def test_create_schematic_still_works_when_dir_already_exists(tmp_path: Path) -> None:
    """Pre-existing directory is left alone (exist_ok=True, no error)."""
    target_dir = tmp_path / "already_there"
    target_dir.mkdir()

    SchematicManager.create_schematic("myschematic", path=str(target_dir))

    assert (target_dir / "myschematic.kicad_sch").exists()
