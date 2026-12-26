"""Classify every integration test by its real collection path."""

from pathlib import Path

import pytest


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    test_root = Path(__file__).resolve().parent
    for item in items:
        if item.path.resolve().is_relative_to(test_root):
            item.add_marker(pytest.mark.integration)
