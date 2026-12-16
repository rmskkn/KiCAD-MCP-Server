"""merge_preserved_keys / preserve_project_settings must restore
``board.design_settings.rule_severities`` from the pre-save snapshot, the same
way they already restore ``net_settings``. ``SaveBoard`` has no setter for an
individual rule's severity, so it always re-serializes whatever was loaded,
silently reverting a direct JSON write such as ``set_design_rules``'
``requireCourtyard``. Other ``design_settings`` keys that ``SaveBoard``
legitimately updates must still take the saved ("after") values."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "python"))

from utils.project_settings_guard import (  # noqa: E402
    merge_preserved_keys,
    preserve_project_settings,
)

pytestmark = pytest.mark.unit


def test_merge_preserved_keys_restores_rule_severities_wholesale():
    before = {
        "board": {
            "design_settings": {
                "rule_severities": {"missing_courtyard": "error", "clearance": "error"},
                "defaults": {"courtyard_line_width": 0.05},
            }
        }
    }
    after = {
        "board": {
            "design_settings": {
                # SaveBoard wrote the stale in-memory severities back...
                "rule_severities": {"missing_courtyard": "ignore", "clearance": "error"},
                # ...but legitimately updated other design_settings fields.
                "defaults": {"courtyard_line_width": 0.1},
                "diff_pair_dimensions": [],
            }
        }
    }

    merged, changed = merge_preserved_keys(before, after)

    assert changed is True
    assert merged["board"]["design_settings"]["rule_severities"] == {
        "missing_courtyard": "error",
        "clearance": "error",
    }
    assert merged["board"]["design_settings"]["defaults"] == {"courtyard_line_width": 0.1}
    assert merged["board"]["design_settings"]["diff_pair_dimensions"] == []


def test_merge_preserved_keys_no_change_when_rule_severities_already_match():
    settings = {"board": {"design_settings": {"rule_severities": {"missing_courtyard": "error"}}}}

    merged, changed = merge_preserved_keys(settings, settings)

    assert changed is False
    assert merged == settings


def test_merge_preserved_keys_handles_missing_rule_severities_key():
    before = {"board": {"design_settings": {}}}
    after = {"board": {"design_settings": {"clearance": "error"}}}

    merged, changed = merge_preserved_keys(before, after)

    assert changed is False
    assert merged == after


def test_preserve_project_settings_restores_rule_severities_across_a_board_save(tmp_path):
    pro = tmp_path / "board.kicad_pro"
    pro.write_text(
        json.dumps(
            {
                "board": {
                    "design_settings": {
                        "rule_severities": {"missing_courtyard": "error"},
                        "defaults": {"courtyard_line_width": 0.05},
                    }
                }
            }
        )
    )
    board_path = str(tmp_path / "board.kicad_pcb")

    with preserve_project_settings(board_path):
        # Simulate pcbnew.SaveBoard: re-serializes the stale in-memory project,
        # reverting the severity we wrote directly while legitimately updating
        # another design_settings field.
        pro.write_text(
            json.dumps(
                {
                    "board": {
                        "design_settings": {
                            "rule_severities": {"missing_courtyard": "ignore"},
                            "defaults": {"courtyard_line_width": 0.1},
                        }
                    }
                }
            )
        )

    data = json.loads(pro.read_text())
    assert data["board"]["design_settings"]["rule_severities"] == {"missing_courtyard": "error"}
    assert data["board"]["design_settings"]["defaults"]["courtyard_line_width"] == 0.1
