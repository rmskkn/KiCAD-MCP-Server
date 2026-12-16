"""set_design_rules / get_design_rules read and write the ``missing_courtyard``
DRC rule severity (``requireCourtyard``) in the ``.kicad_pro``'s
``rule_severities`` -- no pcbnew SWIG setter exists for an individual rule's
severity, so this is the only place either tool can observe or change it."""

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "python"))

from commands.design_rules import DesignRuleCommands  # noqa: E402

pytestmark = pytest.mark.unit


def _project(tmp_path: Path, rule_severities) -> Path:
    pro = tmp_path / "board.kicad_pro"
    design_settings = {}
    if rule_severities is not None:
        design_settings["rule_severities"] = rule_severities
    pro.write_text(json.dumps({"board": {"design_settings": design_settings}}))
    return pro


def _board(tmp_path: Path) -> MagicMock:
    board = MagicMock(name="board")
    board.GetFileName.return_value = str(tmp_path / "board.kicad_pcb")
    return board


def _severities(pro: Path) -> dict:
    data = json.loads(pro.read_text())
    return data["board"]["design_settings"]["rule_severities"]


def test_require_courtyard_true_writes_missing_courtyard_error(tmp_path):
    pro = _project(tmp_path, {"missing_courtyard": "ignore"})
    board = _board(tmp_path)
    result = DesignRuleCommands(board).set_design_rules({"requireCourtyard": True})

    assert result["success"] is True, result
    assert "warnings" not in result
    assert _severities(pro)["missing_courtyard"] == "error"
    assert result["rules"]["requireCourtyard"] is True


def test_require_courtyard_false_writes_missing_courtyard_ignore(tmp_path):
    pro = _project(tmp_path, {"missing_courtyard": "error"})
    board = _board(tmp_path)
    result = DesignRuleCommands(board).set_design_rules({"requireCourtyard": False})

    assert result["success"] is True, result
    assert _severities(pro)["missing_courtyard"] == "ignore"
    assert result["rules"]["requireCourtyard"] is False


def test_require_courtyard_absent_does_not_touch_rule_severities(tmp_path):
    pro = _project(tmp_path, {"missing_courtyard": "ignore"})
    before = pro.read_text()
    board = _board(tmp_path)
    result = DesignRuleCommands(board).set_design_rules({"clearance": 0.2})

    assert result["success"] is True, result
    assert pro.read_text() == before


def test_get_design_rules_reads_error_severity_as_require_courtyard_true(tmp_path):
    _project(tmp_path, {"missing_courtyard": "error"})
    board = _board(tmp_path)
    result = DesignRuleCommands(board).get_design_rules({})

    assert result["success"] is True, result
    assert result["rules"]["requireCourtyard"] is True


def test_get_design_rules_reads_ignore_severity_as_require_courtyard_false(tmp_path):
    _project(tmp_path, {"missing_courtyard": "ignore"})
    board = _board(tmp_path)
    result = DesignRuleCommands(board).get_design_rules({})

    assert result["success"] is True, result
    assert result["rules"]["requireCourtyard"] is False


def test_get_design_rules_without_rule_severities_key_omits_require_courtyard(tmp_path):
    _project(tmp_path, None)
    board = _board(tmp_path)
    result = DesignRuleCommands(board).get_design_rules({})

    assert result["success"] is True, result
    assert "requireCourtyard" not in result["rules"]


def test_missing_project_file_warns_and_still_succeeds(tmp_path):
    board = _board(tmp_path)  # no .kicad_pro written at all
    result = DesignRuleCommands(board).set_design_rules({"requireCourtyard": True})

    assert result["success"] is True, result
    assert any("kicad_pro" in w for w in result["warnings"]), result
