"""Tests for KnowledgeBase YAML loading and platform/SEO/niche rule access."""

from src.application.services.knowledge_base import KnowledgeBase


class TestKnowledgeBaseLoad:
    """Test KnowledgeBase.load() with real config/knowledge YAMLs."""

    def test_load_tiktok_platform_spec(self):
        """TikTok spec: width, sweet_spot_s, hashtags_max."""
        kb = KnowledgeBase.load(config_dir="config/knowledge")
        tiktok_spec = kb.platform_spec("tiktok")

        assert tiktok_spec["width"] == 1080
        assert tiktok_spec["sweet_spot_s"] == [15, 34]
        assert tiktok_spec["hashtags_max"] == 5

    def test_load_reels_platform_spec(self):
        """Reels spec: caption_visible_chars."""
        kb = KnowledgeBase.load(config_dir="config/knowledge")
        reels_spec = kb.platform_spec("reels")

        assert reels_spec["caption_visible_chars"] == 125

    def test_load_seo_rules(self):
        """SEO rules: title_max_chars."""
        kb = KnowledgeBase.load(config_dir="config/knowledge")
        seo = kb.seo_rules()

        assert seo["title_max_chars"] == 60

    def test_load_strict_shorts_editorial_rules(self):
        kb = KnowledgeBase.load(config_dir="config/knowledge")
        rules = kb.shorts_editorial_rules()

        assert rules["quality"]["minimum_real_source_height"] == 720
        assert rules["selection"]["minimum_signal_confidence"] == 0.75
        assert rules["selection"]["allow_unclassified_key_moments"] is False
        assert rules["cta"]["required_per_short"] is True

    def test_load_live_shorts_evidence_catalog(self):
        kb = KnowledgeBase.load(config_dir="config/knowledge")
        catalog = kb.live_shorts_evidence_catalog()

        assert catalog["sources"]["source_media"]["collector"] == "ffprobe"
        assert catalog["sources"]["current_content_watch"]["required"] is True
        assert catalog["release_gate"]["remote_write_before_explicit_approval"] == "forbidden"

    def test_load_niche_hints_arma(self):
        """Niche hints for Arma: case-insensitive game match, has arma in hashtag_seeds."""
        kb = KnowledgeBase.load(config_dir="config/knowledge")
        hints = kb.niche_hints("Arma Reforger")

        assert "hashtag_seeds" in hints
        assert "arma" in hints["hashtag_seeds"]

    def test_missing_config_dir_returns_empty_platform_spec(self):
        """Missing config dir: no exception, platform_spec returns empty dict."""
        kb = KnowledgeBase.load(config_dir="config/knowledge_nao_existe_xyz")
        tiktok_spec = kb.platform_spec("tiktok")

        assert tiktok_spec == {}

    def test_learning_ledger_observations_are_recovered_as_prior(self, tmp_path, monkeypatch):
        import json

        learning = tmp_path / "learning"
        learning.mkdir()
        (learning / "seo_packaging.json").write_text(
            json.dumps(
                {
                    "live:title:ctr": {
                        "observations": [
                            {
                                "value": 0.042,
                                "source": "youtube_analytics",
                                "evidence_id": "evidence-1",
                                "observed_at": "2026-11-20T00:00:00+00:00",
                                "dimensions": {"format": "live"},
                            }
                        ]
                    }
                }
            )
        )
        monkeypatch.setenv("STORAGE_PATH", str(tmp_path))

        prior = KnowledgeBase.load(config_dir="config/knowledge").learned_patterns

        assert prior["status"] == "OK"
        assert prior["observations"][0]["key"] == "live:title:ctr"
        assert prior["observations"][0]["value"] == 0.042
        assert prior["observations"][0]["evidence_id"] == "evidence-1"
