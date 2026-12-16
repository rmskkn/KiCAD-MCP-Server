"""Robust resolution of the ``kicad-cli`` executable.

KiCad's Windows installer does **not** add ``KiCad\\<ver>\\bin`` to ``PATH``, so a
bare ``shutil.which("kicad-cli")`` fails on an otherwise-normal install even though
``kicad-cli.exe`` is sitting right there in the install's ``bin`` directory. Every MCP
tool that shells out to ``kicad-cli`` (netlist/gerber/drill/pos/pdf/svg/... exports,
ERC/DRC) then fails with a misleading "not found in PATH" error.

This module centralises resolution so every cli-backed tool uses the same logic:

    1. Explicit override: ``$KICAD_CLI`` / ``$KICAD_CLI_PATH`` (if set). An explicit
       override is authoritative — if it is set but does not point at a real file we
       refuse to silently fall back to a different binary.
    2. Adjacent to the running interpreter: ``Path(sys.executable).parent / kicad-cli``.
       The MCP backend runs under KiCad's bundled Python (``KiCad\\<ver>\\bin\\python``,
       which is how it imports ``pcbnew``); ``kicad-cli`` lives in that same ``bin``
       directory, making this the most reliable source for this server.
    3. ``PATH`` lookup.
    4. Known per-OS install locations (newest KiCad version first).

The resolved path is cached. The environment override is re-checked on every call so a
test (or a user) can change it without a stale cache masking the new value.
"""

import logging
import os
import platform
import re
import shutil
import sys
from pathlib import Path
from typing import List, Optional

logger = logging.getLogger("kicad_interface")

_ENV_VARS = ("KICAD_CLI", "KICAD_CLI_PATH")
_cached_cli: Optional[str] = None

# Matches the board's "(layers ... )" s-expr block, e.g.:
#   (layers
#       (0 "F.Cu" signal)
#       (31 "B.Cu" signal)
#       ...
#   )
_LAYERS_BLOCK_RE = re.compile(r"\(layers\b(.*?)\n\s*\)\n", re.DOTALL)
_LAYER_NAME_RE = re.compile(r'\(\s*-?\d+\s+"([^"]+)"')


def read_board_layer_names(board_path: str) -> List[str]:
    """Return the untranslated layer names declared in a ``.kicad_pcb``'s
    ``(layers ...)`` block, in file order.

    KiCad 10's ``kicad-cli pcb export pdf/svg/dxf`` exit 1 if ``--layers`` is
    omitted — unlike ``gerbers``/``step``/``pos``/etc, which happily default to
    every enabled layer. Callers use this to build that same "every enabled
    layer" default for the PDF/SVG/DXF plot commands rather than failing when
    the caller didn't ask for a specific subset.

    Returns an empty list if the file can't be read or has no layers block;
    callers should treat that as "no default available" rather than an error.
    """
    try:
        text = Path(board_path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    match = _LAYERS_BLOCK_RE.search(text)
    if not match:
        return []
    return _LAYER_NAME_RE.findall(match.group(1))


# Copper layers use the ".Cu" suffix (F.Cu, B.Cu, In1.Cu, ...). These plus the
# front/back silkscreen, soldermask and fab layers are the GUI Plot dialog's
# usual "one sheet per layer" default set; Edge.Cuts is kept separate as a
# *common* layer (drawn on every page/file) rather than mixed into the list,
# mirroring KiCad's own Plot dialog. Internal (margin, courtyard, user-drawing,
# adhesive/paste) layers are deliberately excluded — they're rarely wanted in
# a default fab/assembly-reference plot and the board may not even define
# them meaningfully.
_DEFAULT_PLOT_EXTRA_LAYERS = ("F.SilkS", "B.SilkS", "F.Mask", "B.Mask", "F.Fab", "B.Fab")
_DEFAULT_PLOT_COMMON_LAYER = "Edge.Cuts"


def default_plot_layers(board_path: str) -> "tuple[List[str], List[str]]":
    """Return ``(layers, common_layers)`` for a readable, GUI-like default plot.

    Used by ``export_pcb_pdf``/``export_pcb_svg``/``export_pcb_dxf`` when the
    caller omits ``layers``. Earlier behaviour defaulted to *every* layer
    declared in the board file stacked onto one page/file via
    ``read_board_layer_names`` — technically satisfies kicad-cli's
    requirement that ``--layers`` not be empty, but the result is unreadable
    (every copper, silkscreen, mask, fab, user and Edge.Cuts layer drawn on
    top of each other).

    This instead picks the board's own copper layers (in file order) plus
    whichever of F/B.SilkS, F/B.Mask, F/B.Fab actually exist in the board's
    ``(layers ...)`` block (empty/undeclared user layers are skipped), and
    returns ``Edge.Cuts`` separately so callers can pass it as
    ``--common-layers`` (drawn on every page/file as a board-outline
    reference) instead of giving it its own page.

    Returns ``([], [])`` if the board has no readable layers block — callers
    should treat that the same as "no default available" and omit
    ``--layers`` entirely, same as before.
    """
    names = read_board_layer_names(board_path)
    if not names:
        return [], []
    present = set(names)
    layers = [name for name in names if name.endswith(".Cu")]
    layers += [name for name in _DEFAULT_PLOT_EXTRA_LAYERS if name in present]
    common_layers = [_DEFAULT_PLOT_COMMON_LAYER] if _DEFAULT_PLOT_COMMON_LAYER in present else []
    return layers, common_layers


def _cli_name() -> str:
    """Executable basename for the current OS."""
    return "kicad-cli.exe" if platform.system() == "Windows" else "kicad-cli"


def _override_value() -> Optional[str]:
    """Return the first non-empty KICAD_CLI / KICAD_CLI_PATH value, or None."""
    for env in _ENV_VARS:
        val = os.environ.get(env)
        if val:
            return val
    return None


def _candidate_paths() -> List[Path]:
    """Well-known per-OS install locations for kicad-cli, newest version first."""
    name = _cli_name()
    system = platform.system()
    candidates: List[Path] = []

    if system == "Windows":
        # Shared root discovery (registry + Program Files + custom C:\KiCad roots,
        # newest first) so cli/symbol/footprint lookups can't drift apart (#286).
        from utils.kicad_roots import windows_kicad_roots

        candidates.extend(root / "bin" / name for root in windows_kicad_roots())
    elif system == "Darwin":
        # Installed bundles first (the DMG layout, the app dragged straight
        # into /Applications, ~/Applications variants — #543), then the
        # well-known binary locations.
        from utils.kicad_roots import macos_kicad_apps

        candidates.extend(app / "Contents" / "MacOS" / name for app in macos_kicad_apps())
        candidates.extend(
            [
                Path("/usr/local/bin") / name,
                Path("/opt/homebrew/bin") / name,
            ]
        )
    else:  # Linux / *nix
        candidates.extend(
            [
                Path("/usr/bin") / name,
                Path("/usr/local/bin") / name,
                Path("/app/bin") / name,  # Flatpak sandbox
                Path("/var/lib/flatpak/app/org.kicad.KiCad/current/active/files/bin") / name,
                Path.home() / ".local" / "bin" / name,
            ]
        )
    return candidates


def resolve_kicad_cli(force: bool = False) -> Optional[str]:
    """Return the absolute path to ``kicad-cli``, or ``None`` if it cannot be found.

    The environment override is honoured first and re-checked on every call. An override
    that is set but invalid returns ``None`` (we do not fall back to auto-detection — the
    user asked for a specific binary). Auto-detected results are cached; pass
    ``force=True`` to bypass the cache.
    """
    global _cached_cli

    # 1. Explicit override — authoritative, always checked first (never cached so a
    #    changed/cleared env var takes effect immediately).
    override = _override_value()
    if override is not None:
        path = Path(override)
        if path.is_file():
            return str(path)
        logger.warning(
            "KICAD_CLI override %r does not point at a file; refusing to fall back to "
            "another kicad-cli. Fix or unset the variable.",
            override,
        )
        return None

    if not force and _cached_cli is not None:
        return _cached_cli

    name = _cli_name()

    # 2. Adjacent to the running interpreter (KiCad's bundled python bin/).
    try:
        adjacent = Path(sys.executable).parent / name
        if adjacent.is_file():
            _cached_cli = str(adjacent)
            return _cached_cli
    except (OSError, ValueError):
        pass

    # 3. PATH.
    on_path = shutil.which(name) or shutil.which("kicad-cli")
    if on_path:
        _cached_cli = on_path
        return _cached_cli

    # 4. Known install locations.
    for candidate in _candidate_paths():
        if candidate.is_file():
            _cached_cli = str(candidate)
            return _cached_cli

    return None


def kicad_cli_not_found_message() -> str:
    """Build a clear, actionable error message listing every location tried.

    Replaces the old bare ``"kicad-cli not found in PATH"`` so users can see exactly
    where the resolver looked and how to point it at their install.
    """
    name = _cli_name()
    lines: List[str] = ["Could not locate kicad-cli. Tried, in order:"]

    override = _override_value()
    if override is not None:
        lines.append(f"  - ${{KICAD_CLI}} = {override}  (set, but not a file)")
    else:
        lines.append("  - $KICAD_CLI / $KICAD_CLI_PATH  (not set)")

    try:
        lines.append(f"  - next to the Python interpreter: {Path(sys.executable).parent / name}")
    except (OSError, ValueError):
        pass
    lines.append(f"  - PATH lookup of {name}")
    for candidate in _candidate_paths():
        lines.append(f"  - {candidate}")

    lines.append(
        "Set the KICAD_CLI environment variable to the full path of kicad-cli "
        "(e.g. on Windows: C:\\Program Files\\KiCad\\10.0\\bin\\kicad-cli.exe) and retry."
    )
    return "\n".join(lines)


def reset_cache() -> None:
    """Clear the cached resolution (primarily for tests)."""
    global _cached_cli
    _cached_cli = None
