"""Superseded by tests/unit/test_bootstrap_contract.py.

The old `00_LEIA_PRIMEIRO_PLANO_MESTRE.md` was removed with owner
authorization; `origins.md` is the current canonical contract.
"""

from pathlib import Path

ROOT = Path(__file__).parents[2]


def test_master_plan_file_was_removed_and_origins_md_replaces_it() -> None:
    assert not (ROOT / "00_LEIA_PRIMEIRO_PLANO_MESTRE.md").exists()
    assert (ROOT / "origins.md").exists()
