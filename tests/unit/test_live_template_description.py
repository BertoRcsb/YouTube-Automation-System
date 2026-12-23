"""Tests for live template description handling."""

from __future__ import annotations

import pytest

from src.application.services.series_templates import SeriesTemplates


@pytest.mark.unit
class TestLiveTemplateDescription:
    def test_live_uses_live_description_template(self):
        """Live broadcasts should use live_description_template if present."""
        templates = SeriesTemplates.load()
        entry = templates.match("arma reforger")

        # Verify the entry has both templates
        assert entry.get("description_template")
        assert entry.get("live_description_template")

        # VOD description should have "Gameplay no PS5, servidor"
        vod_desc = templates.render_description(
            entry,
            payoff="Test payoff",
            server="BR-01",
            cta="Test CTA",
            chapters=""
        )
        assert "Gameplay no PS5, servidor" in vod_desc
        assert "BR-01" in vod_desc

        # Live description should have "Lives todo dia às 21h no J4CKASS"
        live_entry = dict(entry)
        live_entry["description_template"] = entry["live_description_template"]
        live_desc = templates.render_description(
            live_entry,
            payoff="Test payoff",
            context="Servidor: BR-01",
            cta="Test CTA"
        )
        assert "Lives todo dia às 21h no J4CKASS" in live_desc
        assert "BR-01" in live_desc

    def test_vod_and_live_descriptions_differ(self):
        """VOD and live descriptions should have different content."""
        templates = SeriesTemplates.load()
        entry = templates.match("arma reforger")

        vod_desc = templates.render_description(
            entry,
            payoff="Test",
            server="BR-01",
            cta="Like",
            chapters=""
        )

        live_entry = dict(entry)
        live_entry["description_template"] = entry["live_description_template"]
        live_desc = templates.render_description(
            live_entry,
            payoff="Test",
            context="Servidor: BR-01",
            cta="Like"
        )

        assert vod_desc != live_desc
        assert "Gameplay no PS5" in vod_desc
        assert "Gameplay no PS5" not in live_desc
        assert "Lives todo dia" in live_desc
        assert "Lives todo dia" not in vod_desc

    def test_unused_slot_raises_error_vod_template(self):
        """Providing a slot that the template doesn't use should raise ValueError."""
        templates = SeriesTemplates.load()
        entry = templates.match("arma reforger")

        # VOD template doesn't have {hook} slot, but we provide payoff=hook
        # The VOD template has: {payoff}, {context}, {cta}, {chapters}, {hashtags}
        with pytest.raises(ValueError) as exc_info:
            templates.render_description(
                entry,
                payoff="Test",
                server="BR-01",
                cta="Like",
                chapters="",
                hashtags="",
                hook="Unused"  # This slot is not in the VOD template
            )
        assert "hook" in str(exc_info.value)
        assert "does not consume" in str(exc_info.value)

    def test_unused_slot_in_live_template_raises_error(self):
        """Unused slots in live template should also raise error."""
        templates = SeriesTemplates.load()
        entry = templates.match("arma reforger")

        live_entry = dict(entry)
        live_entry["description_template"] = entry["live_description_template"]

        # Live template has: {payoff}, {context}, {cta}, {hashtags}
        # It doesn't have {chapters} or {server}
        with pytest.raises(ValueError) as exc_info:
            templates.render_description(
                live_entry,
                payoff="Test",
                context="Servidor: BR-01",
                cta="Like",
                hashtags="",
                chapters="Ch1\nCh2"  # This slot is not in the live template
            )
        assert "chapters" in str(exc_info.value)

    def test_all_slots_consumed_renders_successfully(self):
        """When all provided slots are in template, rendering succeeds."""
        templates = SeriesTemplates.load()
        entry = templates.match("arma reforger")

        # VOD template needs: payoff, context, cta, chapters, hashtags
        # context is optional (can be empty)
        vod_desc = templates.render_description(
            entry,
            payoff="Big win",
            context="Base attacked",
            cta="Leave a like",
            chapters="0:00 Start\n1:30 Action",
            hashtags="#ArmaReforger #PS5"
        )
        assert "Big win" in vod_desc
        assert "Base attacked" in vod_desc
        assert "Leave a like" in vod_desc

    def test_empty_template_accepts_no_slots(self):
        """Template with no placeholders should reject any provided slots."""
        templates = SeriesTemplates.load()
        entry = {"description_template": "Fixed description text"}

        with pytest.raises(ValueError) as exc_info:
            templates.render_description(entry, payoff="Test")
        assert "payoff" in str(exc_info.value)

    def test_empty_template_no_slots_succeeds(self):
        """Template with no placeholders and no slots should succeed."""
        templates = SeriesTemplates.load()
        entry = {"description_template": "Fixed description text"}

        result = templates.render_description(entry)
        # Spec 021: every rendered description also carries the site and Instagram block.
        assert result.startswith("Fixed description text")
        assert "https://j4ckass.pages.dev/" in result
