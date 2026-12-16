"""Unit tests for the kicad-cli-backed export handlers on ``KiCADInterface``.

These handlers (``_handle_export_*``) shell out to ``kicad-cli``. The tests mock
the subprocess call and the filesystem, then assert command construction,
validation, and error handling. No real ``kicad-cli`` binary, board, or
schematic is touched.

conftest.py pre-installs a MagicMock for ``pcbnew`` in sys.modules so
kicad_interface imports without a real KiCAD install.
"""

import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "python"))

pytestmark = pytest.mark.unit

from kicad_interface import KiCADInterface  # noqa: E402

# (handler suffix, minimal params) — correct output key per handler, schematicPath for sch tools
PCB_HANDLERS = [
    ("gerbers", {"outputDir": "/out"}),
    ("drill", {"outputDir": "/out"}),
    ("ipc2581", {"outputPath": "/out/x.xml"}),
    ("odb", {"outputPath": "/out/x.zip"}),
    ("ipcd356", {"outputPath": "/out/x.d356"}),
    ("gencad", {"outputPath": "/out/x.cad"}),
    ("pos", {"outputPath": "/out/x.pos"}),
    ("pcb_pdf", {"outputPath": "/out/x.pdf"}),
    ("pcb_svg", {"outputPath": "/out/x.svg"}),
    ("pcb_dxf", {"outputPath": "/out/x.dxf"}),
    ("3d_cli", {"outputPath": "/out/x.step", "format": "step"}),
]
SCH_HANDLERS = [
    ("sch_bom", {"outputPath": "/out/b.csv", "schematicPath": "/p/x.kicad_sch"}),
    ("sch_pdf", {"outputPath": "/out/b.pdf", "schematicPath": "/p/x.kicad_sch"}),
    ("sch_python_bom", {"outputPath": "/out/b.xml", "schematicPath": "/p/x.kicad_sch"}),
    ("sch_svg", {"outputDir": "/out", "schematicPath": "/p/x.kicad_sch"}),
    ("sch_dxf", {"outputDir": "/out", "schematicPath": "/p/x.kicad_sch"}),
    ("sch_hpgl", {"outputDir": "/out", "schematicPath": "/p/x.kicad_sch"}),
    ("sch_ps", {"outputDir": "/out", "schematicPath": "/p/x.kicad_sch"}),
]
ALL_HANDLERS = PCB_HANDLERS + SCH_HANDLERS


def _make_iface():
    """KiCADInterface instance with the cli/board-path helpers mocked."""
    iface = KiCADInterface.__new__(KiCADInterface)
    iface.board = None
    iface._find_kicad_cli_static = MagicMock(return_value="kicad-cli")
    iface._current_board_path = MagicMock(return_value="/proj/board.kicad_pcb")
    return iface


def _call(iface, suffix, params, rc=0, stderr=""):
    """Invoke a handler with subprocess + filesystem mocked. Returns (result, run_mock)."""
    method = getattr(iface, f"_handle_export_{suffix}")
    fake = SimpleNamespace(returncode=rc, stdout="", stderr=stderr)
    with (
        patch("subprocess.run", return_value=fake) as run,
        patch("pathlib.Path.exists", return_value=True),
        patch("pathlib.Path.mkdir"),
        patch("pathlib.Path.iterdir", return_value=[]),
        patch("pathlib.Path.is_file", return_value=True),
    ):
        result = method(dict(params))
    return result, run


class TestAllHandlers:
    @pytest.mark.parametrize("suffix,params", ALL_HANDLERS)
    def test_success_invokes_kicad_cli(self, suffix, params):
        iface = _make_iface()
        result, run = _call(iface, suffix, params, rc=0)
        assert result["success"] is True, result
        run.assert_called_once()
        cmd = run.call_args.args[0]
        assert cmd[0] == "kicad-cli"
        assert cmd[1] in ("pcb", "sch")
        assert cmd[2] == "export"

    @pytest.mark.parametrize("suffix,params", ALL_HANDLERS)
    def test_cli_not_found(self, suffix, params):
        iface = _make_iface()
        iface._find_kicad_cli_static = MagicMock(return_value=None)
        result, _ = _call(iface, suffix, params)
        assert result["success"] is False
        assert "kicad-cli" in result["message"].lower()

    @pytest.mark.parametrize("suffix,params", ALL_HANDLERS)
    def test_subprocess_failure_propagates(self, suffix, params):
        iface = _make_iface()
        result, _ = _call(iface, suffix, params, rc=1, stderr="boom")
        assert result["success"] is False


class TestValidation:
    def test_missing_output_errors(self):
        iface = _make_iface()
        result, _ = _call(iface, "gerbers", {})
        assert result["success"] is False

    def test_pcb_no_board_resolvable_errors(self):
        iface = _make_iface()
        iface._current_board_path = MagicMock(return_value=None)
        result, _ = _call(iface, "ipc2581", {"outputPath": "/o/x.xml"})
        assert result["success"] is False

    def test_sch_missing_schematic_errors(self):
        iface = _make_iface()
        result, _ = _call(iface, "sch_bom", {"outputPath": "/o/b.csv"})
        assert result["success"] is False


class TestFlagConstruction:
    """Detailed flag mapping for the originally-authored handlers."""

    def test_gerbers_flags(self):
        iface = _make_iface()
        _, run = _call(
            iface,
            "gerbers",
            {
                "outputDir": "/out",
                "layers": ["F.Cu", "B.Cu"],
                "subtractSoldermask": True,
                "noX2": True,
                "precision": 5,
            },
        )
        cmd = run.call_args.args[0]
        assert "--subtract-soldermask" in cmd
        assert "--no-x2" in cmd
        assert "--layers" in cmd
        assert "F.Cu,B.Cu" in cmd
        assert cmd[cmd.index("--precision") + 1] == "5"

    def test_gerbers_omitted_flags_absent(self):
        iface = _make_iface()
        _, run = _call(iface, "gerbers", {"outputDir": "/out"})
        cmd = run.call_args.args[0]
        assert "--no-x2" not in cmd
        assert "--subtract-soldermask" not in cmd

    def test_drill_flags(self):
        iface = _make_iface()
        _, run = _call(
            iface,
            "drill",
            {
                "outputDir": "/out",
                "format": "gerber",
                "excellonSeparateTh": True,
                "generateMap": True,
            },
        )
        cmd = run.call_args.args[0]
        assert "--excellon-separate-th" in cmd
        assert "--generate-map" in cmd
        assert cmd[cmd.index("--format") + 1] == "gerber"

    def test_ipc2581_bom_column_mapping(self):
        iface = _make_iface()
        _, run = _call(
            iface,
            "ipc2581",
            {"outputPath": "/o/x.xml", "bomColIntId": "FAST P/N"},
        )
        cmd = run.call_args.args[0]
        assert cmd[cmd.index("--bom-col-int-id") + 1] == "FAST P/N"


# --- export_pcb_pdf/svg/dxf default --layers (kicad-cli exit 1 without it) --
# `kicad-cli pcb export pdf/svg/dxf` exits 1 if --layers is omitted, unlike
# gerbers/step/pos/etc. which default to every enabled layer. These handlers
# must fall back to a readable GUI-Plot-dialog-like default (one layer per
# page/file, Edge.Cuts as a common outline, multipage/multi mode) rather than
# stacking every board layer onto a single page/file, and rather than
# failing.

_BOARD_WITH_LAYERS = """(kicad_pcb
\t(layers
\t\t(0 "F.Cu" signal)
\t\t(2 "B.Cu" signal)
\t\t(25 "Edge.Cuts" user)
\t)
\t(setup
\t)
)
"""

_MODE_FLAG = {
    "pcb_pdf": "--mode-multipage",
    "pcb_svg": "--mode-multi",
    "pcb_dxf": "--mode-multi",
}


class TestPlotDefaultLayers:
    @pytest.mark.parametrize("suffix", ["pcb_pdf", "pcb_svg", "pcb_dxf"])
    def test_falls_back_to_default_layers_when_omitted(self, suffix, tmp_path):
        """No explicit layers: copper layers go to --layers, Edge.Cuts goes to
        --common-layers (not mixed into --layers), and the readable
        multipage/multi mode flag is added automatically."""
        board = tmp_path / "board.kicad_pcb"
        board.write_text(_BOARD_WITH_LAYERS)
        iface = _make_iface()
        iface._current_board_path = MagicMock(return_value=str(board))

        result, run = _call(iface, suffix, {"outputPath": "/out/x"})

        assert result["success"] is True, result
        cmd = run.call_args.args[0]
        assert "--layers" in cmd
        assert cmd[cmd.index("--layers") + 1] == "F.Cu,B.Cu"
        assert "--common-layers" in cmd
        assert cmd[cmd.index("--common-layers") + 1] == "Edge.Cuts"
        assert _MODE_FLAG[suffix] in cmd

    @pytest.mark.parametrize("suffix", ["pcb_pdf", "pcb_svg", "pcb_dxf"])
    def test_explicit_layers_are_not_overridden(self, suffix, tmp_path):
        """Explicit layers: today's exact prior behaviour — no common-layers
        default, no automatic mode flag."""
        board = tmp_path / "board.kicad_pcb"
        board.write_text(_BOARD_WITH_LAYERS)
        iface = _make_iface()
        iface._current_board_path = MagicMock(return_value=str(board))

        result, run = _call(iface, suffix, {"outputPath": "/out/x", "layers": ["F.Cu"]})

        assert result["success"] is True, result
        cmd = run.call_args.args[0]
        assert cmd[cmd.index("--layers") + 1] == "F.Cu"
        assert "--common-layers" not in cmd
        assert _MODE_FLAG[suffix] not in cmd

    @pytest.mark.parametrize("suffix", ["pcb_pdf", "pcb_svg", "pcb_dxf"])
    def test_explicit_mode_flag_is_respected_over_the_default(self, suffix, tmp_path):
        """No explicit layers but an explicit mode flag: the default layer
        set still applies, but the auto-multipage/multi selection is skipped
        in favour of the caller's own mode choice."""
        board = tmp_path / "board.kicad_pcb"
        board.write_text(_BOARD_WITH_LAYERS)
        iface = _make_iface()
        iface._current_board_path = MagicMock(return_value=str(board))

        result, run = _call(iface, suffix, {"outputPath": "/out/x", "modeSingle": True})

        assert result["success"] is True, result
        cmd = run.call_args.args[0]
        assert "--mode-single" in cmd
        assert _MODE_FLAG[suffix] not in cmd
        # the default layer set is still applied even with an explicit mode
        assert cmd[cmd.index("--layers") + 1] == "F.Cu,B.Cu"

    @pytest.mark.parametrize("suffix", ["pcb_pdf", "pcb_svg", "pcb_dxf"])
    def test_no_default_available_omits_the_flag(self, suffix, tmp_path):
        """A board file with no readable (layers ...) block: --layers is left
        off rather than guessed at, same as kicad-cli's own default, and no
        mode flag is forced either (there's nothing to usefully paginate)."""
        board = tmp_path / "board.kicad_pcb"
        board.write_text("(kicad_pcb\n)\n")
        iface = _make_iface()
        iface._current_board_path = MagicMock(return_value=str(board))

        _, run = _call(iface, suffix, {"outputPath": "/out/x"})

        cmd = run.call_args.args[0]
        assert "--layers" not in cmd
        assert "--common-layers" not in cmd
        assert _MODE_FLAG[suffix] not in cmd

    def test_gerber_single_uses_the_gerbers_subcommand(self):
        """kicad-cli has no 'gerber' subcommand (only 'gerbers'); the old
        singular name made export_gerber_single always exit 1."""
        iface = _make_iface()
        _, run = _call(iface, "gerber_single", {"outputPath": "/out/x.gbr", "layers": ["F.Cu"]})
        cmd = run.call_args.args[0]
        assert cmd[:4] == ["kicad-cli", "pcb", "export", "gerbers"]


# --- export_gerber_single writes exactly one Gerber file, as promised -----
# `kicad-cli pcb export gerbers` treats --output as a directory and always
# writes one file per layer plus a .gbrjob job file, even for one layer.
# These tests run kicad-cli (mocked) against a real temp output directory so
# the handler's own file-count validation and the final move/rename are
# exercised for real, not through the generic Path-mocking harness above.


def _iface_with_board(board_path):
    iface = KiCADInterface.__new__(KiCADInterface)
    iface.board = None
    iface._find_kicad_cli_static = MagicMock(return_value="kicad-cli")
    iface._current_board_path = MagicMock(return_value=str(board_path))
    return iface


class TestGerberSingleExactlyOneFile:
    def test_single_layer_moves_the_one_file_to_a_file_path(self, tmp_path):
        board = tmp_path / "board.kicad_pcb"
        board.write_text("(kicad_pcb)")
        iface = _iface_with_board(board)
        dest = tmp_path / "out" / "single.gbr"

        def fake_run(cmd, **kwargs):
            out_dir = Path(cmd[cmd.index("--output") + 1])
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / "board-F_Cu.gbr").write_text("G04 #@! TF.GenerationSoftware,KiCad*\n")
            (out_dir / "board-job.gbrjob").write_text("{}")
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        with patch("subprocess.run", side_effect=fake_run) as run:
            result = iface._handle_export_gerber_single(
                {"outputPath": str(dest), "layers": ["F.Cu"]}
            )

        assert result["success"] is True, result
        assert Path(result["outputPath"]) == dest.resolve()
        assert dest.read_text().startswith("G04")
        # the job file was discarded, not copied alongside the dest file
        assert not (dest.parent / "board-job.gbrjob").exists()
        tmp_dir_used = Path(run.call_args.args[0][run.call_args.args[0].index("--output") + 1])
        assert not tmp_dir_used.exists()  # TemporaryDirectory cleaned up

    def test_single_layer_to_directory_destination_keeps_kicad_filename(self, tmp_path):
        board = tmp_path / "board.kicad_pcb"
        board.write_text("(kicad_pcb)")
        iface = _iface_with_board(board)
        dest_dir = tmp_path / "gerbers"
        dest_dir.mkdir()

        def fake_run(cmd, **kwargs):
            out_dir = Path(cmd[cmd.index("--output") + 1])
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / "board-Edge_Cuts.gbr").write_text("G04 edge*\n")
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        with patch("subprocess.run", side_effect=fake_run):
            result = iface._handle_export_gerber_single(
                {"outputPath": str(dest_dir) + "/", "layers": ["Edge.Cuts"]}
            )

        assert result["success"] is True, result
        produced = list(dest_dir.iterdir())
        assert len(produced) == 1
        assert produced[0].name == "board-Edge_Cuts.gbr"
        assert Path(result["outputPath"]) == produced[0].resolve()

    def test_zero_output_files_fails_clearly(self, tmp_path):
        board = tmp_path / "board.kicad_pcb"
        board.write_text("(kicad_pcb)")
        iface = _iface_with_board(board)

        def fake_run(cmd, **kwargs):
            out_dir = Path(cmd[cmd.index("--output") + 1])
            out_dir.mkdir(parents=True, exist_ok=True)
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        with patch("subprocess.run", side_effect=fake_run):
            result = iface._handle_export_gerber_single(
                {"outputPath": str(tmp_path / "x.gbr"), "layers": ["F.Cu"]}
            )

        assert result["success"] is False
        assert "no" in result["message"].lower()

    def test_multiple_output_files_fails_clearly(self, tmp_path):
        board = tmp_path / "board.kicad_pcb"
        board.write_text("(kicad_pcb)")
        iface = _iface_with_board(board)

        def fake_run(cmd, **kwargs):
            out_dir = Path(cmd[cmd.index("--output") + 1])
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / "board-F_Cu.gbr").write_text("G04*\n")
            (out_dir / "board-B_Cu.gbr").write_text("G04*\n")
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        with patch("subprocess.run", side_effect=fake_run):
            result = iface._handle_export_gerber_single(
                {"outputPath": str(tmp_path / "x.gbr"), "layers": ["F.Cu", "B.Cu"]}
            )

        assert result["success"] is False
        assert "2" in result["message"] or "multiple" in result["message"].lower()
        assert "export_gerbers" in result["message"]
