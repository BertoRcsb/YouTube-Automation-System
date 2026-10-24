"""Auto-apply the `e2e` marker to every test collected under tests/e2e."""

import pytest


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        item.add_marker(pytest.mark.e2e)
