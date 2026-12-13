"""Auto-apply the `api` marker to every test collected under tests/api."""

import pytest


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        item.add_marker(pytest.mark.api)
