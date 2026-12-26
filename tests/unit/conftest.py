"""Auto-apply the `unit` marker to every test collected under tests/unit.

`make test-unit` runs `pytest tests/unit -m unit`; without this hook, only the
handful of modules that set `pytestmark = pytest.mark.unit` explicitly were
ever selected (444 of 868 at last count), silently skipping the rest of the
suite.
"""

from pathlib import Path

import pytest


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    test_root = Path(__file__).resolve().parent
    for item in items:
        if item.path.resolve().is_relative_to(test_root):
            item.add_marker(pytest.mark.unit)
