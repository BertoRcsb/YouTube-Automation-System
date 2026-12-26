"""Tests for the live research payload assembly orchestration."""

from datetime import UTC, datetime

import pytest

from src.application.services.live_prepare_research import (
    adapt_message_for_mode,
    assemble_research_payload,
    classify_pve_pvp,
)
from src.application.services.research.payload import (
    ResearchPayload,
    ResearchReference,
    VidIQPolicy,
)
from src.domain.value_objects.observed_value import ObservedValue


@pytest.fixture
def now_utc() -> datetime:
    """Provide a timezone-aware UTC datetime for tests."""
    return datetime.now(UTC)


@pytest.fixture
def sample_own_metrics(now_utc: datetime) -> tuple[tuple[str, ObservedValue], ...]:
    """Create sample own metrics."""
    return (
        (
            "avg_views",
            ObservedValue(
                status="MEASURED",
                value=1500,
                unit="views",
                source="own_channel_history",
                observed_at=now_utc,
            ),
        ),
        (
            "avg_engagement",
            ObservedValue(
                status="MEASURED",
                value=42.5,
                unit="percent",
                source="own_channel_history",
                observed_at=now_utc,
            ),
        ),
    )


@pytest.fixture
def sample_brazilian_references(now_utc: datetime) -> tuple[ResearchReference, ...]:
    """Create 10 sample Brazilian references."""
    refs = []
    for i in range(10):
        refs.append(
            ResearchReference(
                channel_id=f"br_channel_{i}",
                video_id=f"br_video_{i}",
                market="BR",
                title=f"Arma Reforger BR Video {i}",
                url=f"https://youtube.com/watch?v=br_video_{i}",
                observed_at=now_utc,
                metrics=(
                    (
                        "views",
                        ObservedValue(
                            status="MEASURED",
                            value=500 + i * 100,
                            unit="views",
                            observed_at=now_utc,
                        ),
                    ),
                ),
                mode="PVP",
            )
        )
    return tuple(refs)


@pytest.fixture
def sample_international_references(now_utc: datetime) -> tuple[ResearchReference, ...]:
    """Create 10 sample international references."""
    refs = []
    for i in range(10):
        refs.append(
            ResearchReference(
                channel_id=f"intl_channel_{i}",
                video_id=f"intl_video_{i}",
                market="INTERNATIONAL",
                title=f"Arma Reforger International Video {i}",
                url=f"https://youtube.com/watch?v=intl_video_{i}",
                observed_at=now_utc,
                metrics=(
                    (
                        "views",
                        ObservedValue(
                            status="MEASURED",
                            value=300 + i * 50,
                            unit="views",
                            observed_at=now_utc,
                        ),
                    ),
                ),
                mode="PVP",
            )
        )
    return tuple(refs)


class TestAssembleResearchPayload:
    """Tests for assemble_research_payload function."""

    def test_assemble_with_valid_collectors(
        self,
        sample_own_metrics: tuple,
        sample_brazilian_references: tuple,
        sample_international_references: tuple,
    ) -> None:
        """Payload assembles successfully with 10+10 references."""

        # Create simple collector lambdas
        def own_collector(ch, g):
            return sample_own_metrics

        def br_collector(g):
            return sample_brazilian_references

        def intl_collector(g):
            return sample_international_references

        payload = assemble_research_payload(
            channel_id="test_channel",
            game="Arma Reforger",
            own_history_collector=own_collector,
            brazilian_collector=br_collector,
            international_collector=intl_collector,
            vidiq_policy=VidIQPolicy(enabled=False),
            vidiq_explicit_order=False,
        )

        assert isinstance(payload, ResearchPayload)
        assert payload.channel_id == "test_channel"
        assert payload.game == "Arma Reforger"
        assert len(payload.own_metrics) == 2
        assert len(payload.brazilian_references) == 10
        assert len(payload.international_references) == 10
        assert payload.vidiq_used is False

    def test_assemble_with_insufficient_brazilian_references(
        self,
        sample_own_metrics: tuple,
        sample_international_references: tuple,
        now_utc: datetime,
    ) -> None:
        """Raises ValueError when Brazilian references < required count."""
        # Only 5 Brazilian references
        insufficient_br = tuple(
            ResearchReference(
                channel_id=f"br_channel_{i}",
                video_id=f"br_video_{i}",
                market="BR",
                title=f"Arma BR {i}",
                url=f"https://youtube.com/watch?v=br_{i}",
                observed_at=now_utc,
            )
            for i in range(5)
        )

        def own_collector(ch, g):
            return sample_own_metrics

        def br_collector(g):
            return insufficient_br

        def intl_collector(g):
            return sample_international_references

        with pytest.raises(
            ValueError,
            match="research requires the configured BR and international reference counts",
        ):
            assemble_research_payload(
                channel_id="test_channel",
                game="Arma Reforger",
                own_history_collector=own_collector,
                brazilian_collector=br_collector,
                international_collector=intl_collector,
            )

    def test_assemble_with_insufficient_international_references(
        self,
        sample_own_metrics: tuple,
        sample_brazilian_references: tuple,
        now_utc: datetime,
    ) -> None:
        """Raises ValueError when international references < required count."""
        # Only 8 international references
        insufficient_intl = tuple(
            ResearchReference(
                channel_id=f"intl_channel_{i}",
                video_id=f"intl_video_{i}",
                market="INTERNATIONAL",
                title=f"Arma Intl {i}",
                url=f"https://youtube.com/watch?v=intl_{i}",
                observed_at=now_utc,
            )
            for i in range(8)
        )

        def own_collector(ch, g):
            return sample_own_metrics

        def br_collector(g):
            return sample_brazilian_references

        def intl_collector(g):
            return insufficient_intl

        with pytest.raises(
            ValueError,
            match="research requires the configured BR and international reference counts",
        ):
            assemble_research_payload(
                channel_id="test_channel",
                game="Arma Reforger",
                own_history_collector=own_collector,
                brazilian_collector=br_collector,
                international_collector=intl_collector,
            )

    def test_assemble_with_vidiq_enabled_and_explicit_order(
        self,
        sample_own_metrics: tuple,
        sample_brazilian_references: tuple,
        sample_international_references: tuple,
    ) -> None:
        """vidiq_used is True when policy enabled AND explicit order given."""

        def own_collector(ch, g):
            return sample_own_metrics

        def br_collector(g):
            return sample_brazilian_references

        def intl_collector(g):
            return sample_international_references

        payload = assemble_research_payload(
            channel_id="test_channel",
            game="Arma Reforger",
            own_history_collector=own_collector,
            brazilian_collector=br_collector,
            international_collector=intl_collector,
            vidiq_policy=VidIQPolicy(enabled=True),
            vidiq_explicit_order=True,
        )

        assert payload.vidiq_used is True

        # Verify vidIQ provenance is present
        vidiq_provenance = [p for p in payload.provenance if p.source.lower() == "vidiq"]
        assert len(vidiq_provenance) == 1
        assert vidiq_provenance[0].source == "vidiq"

    def test_assemble_with_vidiq_enabled_but_no_explicit_order(
        self,
        sample_own_metrics: tuple,
        sample_brazilian_references: tuple,
        sample_international_references: tuple,
    ) -> None:
        """vidiq_used is False when policy enabled but explicit order NOT given."""

        def own_collector(ch, g):
            return sample_own_metrics

        def br_collector(g):
            return sample_brazilian_references

        def intl_collector(g):
            return sample_international_references

        payload = assemble_research_payload(
            channel_id="test_channel",
            game="Arma Reforger",
            own_history_collector=own_collector,
            brazilian_collector=br_collector,
            international_collector=intl_collector,
            vidiq_policy=VidIQPolicy(enabled=True),
            vidiq_explicit_order=False,
        )

        assert payload.vidiq_used is False

        # Verify NO vidIQ provenance is present
        vidiq_provenance = [p for p in payload.provenance if p.source.lower() == "vidiq"]
        assert len(vidiq_provenance) == 0

    def test_assemble_provenance_includes_own_history(
        self,
        sample_own_metrics: tuple,
        sample_brazilian_references: tuple,
        sample_international_references: tuple,
    ) -> None:
        """Provenance always includes own_channel_history entry."""

        def own_collector(ch, g):
            return sample_own_metrics

        def br_collector(g):
            return sample_brazilian_references

        def intl_collector(g):
            return sample_international_references

        payload = assemble_research_payload(
            channel_id="test_channel",
            game="Arma Reforger",
            own_history_collector=own_collector,
            brazilian_collector=br_collector,
            international_collector=intl_collector,
        )

        own_history_provenance = [
            p for p in payload.provenance if p.source == "own_channel_history"
        ]
        assert len(own_history_provenance) == 1

    def test_assemble_with_custom_reference_counts(self, now_utc: datetime) -> None:
        """Custom required counts are respected."""

        def own_collector(ch, g):
            return ()

        # Only 3 Brazilian references
        def br_collector(g):
            return tuple(
                ResearchReference(
                    channel_id=f"br_channel_{i}",
                    video_id=f"br_video_{i}",
                    market="BR",
                    title=f"Arma BR {i}",
                    url=f"https://youtube.com/watch?v=br_{i}",
                    observed_at=now_utc,
                )
                for i in range(3)
            )

        # 5 international references
        def intl_collector(g):
            return tuple(
                ResearchReference(
                    channel_id=f"intl_channel_{i}",
                    video_id=f"intl_video_{i}",
                    market="INTERNATIONAL",
                    title=f"Arma Intl {i}",
                    url=f"https://youtube.com/watch?v=intl_{i}",
                    observed_at=now_utc,
                )
                for i in range(5)
            )

        # Should succeed with lower requirements
        payload = assemble_research_payload(
            channel_id="test_channel",
            game="Arma Reforger",
            own_history_collector=own_collector,
            brazilian_collector=br_collector,
            international_collector=intl_collector,
            required_brazilian=3,
            required_international=5,
        )

        assert payload.brazilian_references == br_collector("Arma Reforger")
        assert payload.international_references == intl_collector("Arma Reforger")

        # Should fail with stricter requirements
        with pytest.raises(ValueError):
            assemble_research_payload(
                channel_id="test_channel",
                game="Arma Reforger",
                own_history_collector=own_collector,
                brazilian_collector=br_collector,
                international_collector=intl_collector,
                required_brazilian=5,
                required_international=5,
            )


class TestClassifyPvePvp:
    """Tests for classify_pve_pvp function."""

    def test_classify_pve_only(self) -> None:
        """Returns PVE when only 'pve' is mentioned."""
        assert classify_pve_pvp("PvE cooperativo") == "PVE"
        assert classify_pve_pvp("pve mode") == "PVE"
        assert classify_pve_pvp("cooperative PVE gameplay") == "PVE"

    def test_classify_pvp_only(self) -> None:
        """Returns PVP when only 'pvp' is mentioned."""
        assert classify_pve_pvp("PvP competitivo") == "PVP"
        assert classify_pve_pvp("pvp mode") == "PVP"
        assert classify_pve_pvp("competitive PVP gameplay") == "PVP"

    def test_classify_mixed(self) -> None:
        """Returns MIXED when both 'pve' and 'pvp' are mentioned."""
        assert classify_pve_pvp("PvE e PvP") == "MIXED"
        assert classify_pve_pvp("modo misto PVE/PVP") == "MIXED"
        assert classify_pve_pvp("PVP and PVE available") == "MIXED"

    def test_classify_unknown(self) -> None:
        """Returns UNKNOWN when neither 'pve' nor 'pvp' is mentioned."""
        assert classify_pve_pvp("cooperativo") == "UNKNOWN"
        assert classify_pve_pvp("competitivo") == "UNKNOWN"
        assert classify_pve_pvp("Arma Reforger gameplay") == "UNKNOWN"
        assert classify_pve_pvp("") == "UNKNOWN"

    def test_classify_case_insensitive(self) -> None:
        """Classification is case-insensitive."""
        assert classify_pve_pvp("PVE") == "PVE"
        assert classify_pve_pvp("pve") == "PVE"
        assert classify_pve_pvp("PvE") == "PVE"
        assert classify_pve_pvp("PVP") == "PVP"
        assert classify_pve_pvp("pvp") == "PVP"
        assert classify_pve_pvp("PvP") == "PVP"


class TestAdaptMessageForMode:
    """Tests for adapt_message_for_mode function."""

    def test_adapt_pve_message(self) -> None:
        """PVE mode appends the PvE-specific phrase."""
        base = "Venha jogar Arma Reforger"
        adapted = adapt_message_for_mode(base, "PVE")
        assert adapted == (
            base + " Relaxa e joga no seu ritmo — aqui no servidor é PvE, sem pressão de PvP."
        )

    def test_adapt_pvp_message(self) -> None:
        """PVP mode appends the PvP-specific phrase."""
        base = "Venha jogar Arma Reforger"
        adapted = adapt_message_for_mode(base, "PVP")
        assert adapted == base + " Quer competir de verdade? Aqui tem PvP de respeito."

    def test_adapt_mixed_message(self) -> None:
        """MIXED mode returns message unchanged."""
        base = "Venha jogar Arma Reforger"
        adapted = adapt_message_for_mode(base, "MIXED")
        assert adapted == base

    def test_adapt_unknown_message(self) -> None:
        """UNKNOWN mode returns message unchanged."""
        base = "Venha jogar Arma Reforger"
        adapted = adapt_message_for_mode(base, "UNKNOWN")
        assert adapted == base

    def test_adapt_with_other_mode(self) -> None:
        """Any unrecognized mode returns message unchanged."""
        base = "Venha jogar Arma Reforger"
        adapted = adapt_message_for_mode(base, "UNCLASSIFIED")
        assert adapted == base

    def test_adapt_does_not_promise_wrong_mode(self) -> None:
        """Verify PVE message doesn't promise PvP and vice versa."""
        base = "Come play with us"

        pve_adapted = adapt_message_for_mode(base, "PVE")
        assert "PvE" in pve_adapted
        assert "PvP de respeito" not in pve_adapted

        pvp_adapted = adapt_message_for_mode(base, "PVP")
        assert "PvP" in pvp_adapted
        assert "sem pressão de PvP" not in pvp_adapted

    def test_adapt_empty_base_message(self) -> None:
        """Adaptation works with empty base message."""
        pve = adapt_message_for_mode("", "PVE")
        assert pve == " Relaxa e joga no seu ritmo — aqui no servidor é PvE, sem pressão de PvP."

        pvp = adapt_message_for_mode("", "PVP")
        assert pvp == " Quer competir de verdade? Aqui tem PvP de respeito."

        mixed = adapt_message_for_mode("", "MIXED")
        assert mixed == ""
