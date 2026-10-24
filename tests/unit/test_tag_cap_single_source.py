"""Verifies packaging_optimizer.py and youtube_max_optimizer.py agree on a
single tag-cap source of truth (TAGS_MAX, read from
config/knowledge/youtube_seo.yaml's tags_max)."""

from __future__ import annotations

import pytest

from src.application.services.knowledge_base import KnowledgeBase
from src.application.services.packaging_optimizer import TAGS_MAX as PACKAGING_TAGS_MAX
from src.application.use_cases.youtube_max_optimizer import TAGS_MAX as MAX_OPTIMIZER_TAGS_MAX


@pytest.mark.unit
class TestTagCapSingleSource:
    def test_both_modules_import_the_same_constant(self):
        assert PACKAGING_TAGS_MAX == MAX_OPTIMIZER_TAGS_MAX

    def test_constant_matches_loaded_config(self):
        expected = int(KnowledgeBase.load().seo.get("tags_max", PACKAGING_TAGS_MAX))
        assert PACKAGING_TAGS_MAX == expected

    def test_config_value_is_twenty(self):
        assert KnowledgeBase.load().seo.get("tags_max") == 20
