"""
Regression test: suggest_alternatives() matched on `category` instead of
`subcategory`, so it never found anything useful.

`suggest_alternatives()` called `search_parts(category=part["subcategory"], ...)`,
but `search_parts`'s `category` arg filters the `category` column, not
`subcategory`. Real data looks like C15127: category="Transistors/Thyristors",
subcategory="MOSFETs", package="SOT-23". Passing subcategory="MOSFETs" as
`category` produced `AND category LIKE '%MOSFETs%'`, which never matches the
broad "Transistors/Thyristors" category string, so alternatives were always
empty — even though thousands of same-subcategory, same-package parts exist.

These tests build a tiny in-schema database (no network, no 438MB snapshot)
and verify alternatives are now found by matching the same subcategory and
package.
"""

import sys
from pathlib import Path

import pytest

# Match the import root used elsewhere in the test suite (python/ on sys.path).
PYTHON_DIR = Path(__file__).resolve().parent.parent / "python"
if str(PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(PYTHON_DIR))

from commands.jlcpcb_parts import JLCPCBPartsManager  # noqa: E402


def _insert(
    mgr: JLCPCBPartsManager,
    lcsc,
    category,
    subcategory,
    package,
    mfr_part,
    library_type="Extended",
    stock=1000,
    price_json="[]",
):
    cur = mgr.conn.cursor()
    cur.execute(
        "INSERT INTO components "
        "(lcsc, category, subcategory, mfr_part, package, manufacturer, "
        "library_type, description, stock, price_json)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            lcsc,
            category,
            subcategory,
            mfr_part,
            package,
            "Acme",
            library_type,
            f"{mfr_part} description",
            stock,
            price_json,
        ),
    )
    cur.execute(
        "INSERT INTO components_fts (rowid, lcsc, description, mfr_part, manufacturer)"
        " SELECT rowid, lcsc, description, mfr_part, manufacturer FROM components WHERE lcsc = ?",
        (lcsc,),
    )
    mgr.conn.commit()


@pytest.fixture()
def manager(tmp_path):
    mgr = JLCPCBPartsManager(db_path=str(tmp_path / "parts.db"))
    # Reference part: same shape as the real-world C15127 report — a broad
    # category ("Transistors/Thyristors") that textually has nothing to do
    # with its subcategory ("MOSFETs").
    _insert(mgr, "C15127", "Transistors/Thyristors", "MOSFETs", "SOT-23", "AO3401A")
    # Same subcategory + package: a true alternative.
    _insert(mgr, "C20917", "Transistors/Thyristors", "MOSFETs", "SOT-23", "SI2301CDS-T1-GE3")
    # Same category, different subcategory, same package: must NOT be offered
    # as an alternative to a MOSFET.
    _insert(mgr, "C8545", "Transistors/Thyristors", "BJTs", "SOT-23", "MMBT3904")
    # Same subcategory, different package: must NOT be offered either.
    _insert(mgr, "C55555", "Transistors/Thyristors", "MOSFETs", "SOT-323", "DMG2305UX-7")
    yield mgr
    mgr.close()


def test_suggest_alternatives_matches_same_subcategory_and_package(manager):
    alternatives = manager.suggest_alternatives("C15127")
    assert [a["lcsc"] for a in alternatives] == ["C20917"]


def test_suggest_alternatives_excludes_other_subcategory(manager):
    alternatives = manager.suggest_alternatives("C15127")
    assert "C8545" not in [a["lcsc"] for a in alternatives]


def test_suggest_alternatives_excludes_other_package(manager):
    alternatives = manager.suggest_alternatives("C15127")
    assert "C55555" not in [a["lcsc"] for a in alternatives]


def test_search_parts_subcategory_filter(manager):
    # subcategory filters the subcategory column, independent of category.
    results = manager.search_parts(subcategory="MOSFETs", in_stock=False)
    assert {r["lcsc"] for r in results} == {"C15127", "C20917", "C55555"}


def test_search_parts_category_alone_still_matches_broad_bucket(manager):
    # category still does its old job: matching the broad category column,
    # which here spans both MOSFETs and BJTs.
    results = manager.search_parts(category="Transistors/Thyristors", in_stock=False)
    assert {r["lcsc"] for r in results} == {"C15127", "C20917", "C8545", "C55555"}
