"""list_libraries.search_paths (#407).

The zod schema declared ``search_paths`` ("extra directories to scan for
libraries") and the handler ignored it entirely. It now scans each given
directory for ``*.pretty`` footprint-library folders, skips any name already
known from a configured fp-lib-table, and reports the rest in
``search_path_libraries`` with their path and source -- merged into
``libraries`` too, so a caller that only reads the plain name list still
sees them.
"""

import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "python"))
from commands.library import LibraryCommands, LibraryManager  # noqa: E402

pytestmark = pytest.mark.unit


def _commands(libraries: dict) -> LibraryCommands:
    mgr = LibraryManager.__new__(LibraryManager)
    mgr.project_path = None
    mgr.footprint_cache = {}
    mgr.libraries = dict(libraries)
    return LibraryCommands(mgr)


def _make_pretty(tmp_path: Path, name: str) -> Path:
    lib = tmp_path / f"{name}.pretty"
    lib.mkdir()
    return lib


def test_search_paths_finds_a_new_pretty_dir(tmp_path: Any) -> None:
    extra_lib = _make_pretty(tmp_path, "ExtraLib")

    result = _commands({"Device": "/stock/Device.pretty"}).list_libraries(
        {"search_paths": [str(tmp_path)]}
    )

    assert result["success"] is True, result
    assert "ExtraLib" in result["libraries"]
    assert result["search_path_libraries"] == [
        {"name": "ExtraLib", "path": str(extra_lib), "source": "search_path"}
    ]


def test_search_paths_skips_a_library_already_in_the_table(tmp_path: Any) -> None:
    _make_pretty(tmp_path, "Device")  # same name as an already-configured library

    result = _commands({"Device": "/stock/Device.pretty"}).list_libraries(
        {"search_paths": [str(tmp_path)]}
    )

    assert result["success"] is True, result
    # No duplicate in the merged list, and it must not appear in
    # search_path_libraries: the configured table entry already covers it.
    assert result["libraries"].count("Device") == 1
    assert result["search_path_libraries"] == []


def test_search_paths_mixes_new_and_already_registered(tmp_path: Any) -> None:
    _make_pretty(tmp_path, "Device")
    extra_lib = _make_pretty(tmp_path, "ExtraLib")

    result = _commands({"Device": "/stock/Device.pretty"}).list_libraries(
        {"search_paths": [str(tmp_path)]}
    )

    assert result["success"] is True, result
    assert sorted(result["libraries"]) == ["Device", "ExtraLib"]
    assert result["search_path_libraries"] == [
        {"name": "ExtraLib", "path": str(extra_lib), "source": "search_path"}
    ]
    assert result["count"] == len(result["libraries"])


def test_no_search_paths_behaves_as_before(tmp_path: Any) -> None:
    result = _commands({"Device": "/stock/Device.pretty"}).list_libraries({})

    assert result["success"] is True, result
    assert result["libraries"] == ["Device"]
    assert result["search_path_libraries"] == []


def test_a_nonexistent_search_path_is_ignored(tmp_path: Any) -> None:
    result = _commands({}).list_libraries({"search_paths": [str(tmp_path / "missing")]})

    assert result["success"] is True, result
    assert result["search_path_libraries"] == []
