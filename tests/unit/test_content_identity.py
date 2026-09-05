"""Tests for the ContentIdentity value object and its pipeline integration."""

from __future__ import annotations

import dataclasses

import click
import pytest

from src.application.services.local_content_analysis import derive_heuristic_identity
from src.domain.value_objects.content_identity import ContentIdentity
from src.infrastructure.ai.claude_vision_provider import ClaudeVisionProvider
from src.interfaces.cli import pipeline_commands
from src.interfaces.cli.pipeline_commands import PipelineRunStore, _resolve_effective_game


class TestContentIdentityDataclass:
    def test_round_trip_serialization(self):
        identity = ContentIdentity(
            game="Arma Reforger",
            subject="helicopter extraction",
            content_type="gameplay",
            confidence=0.85,
            evidence=("HUD visible", "narrator names the game"),
        )
        data = identity.to_dict()
        assert data == {
            "game": "Arma Reforger",
            "subject": "helicopter extraction",
            "content_type": "gameplay",
            "confidence": 0.85,
            "evidence": ["HUD visible", "narrator names the game"],
        }
        assert ContentIdentity.from_dict(data) == identity

    def test_frozen(self):
        identity = ContentIdentity(game="X")
        with pytest.raises(dataclasses.FrozenInstanceError):
            identity.game = "Y"  # type: ignore[misc]

    def test_from_dict_defensive_defaults(self):
        identity = ContentIdentity.from_dict({"game": "Battlefield 6"})
        assert identity.game == "Battlefield 6"
        assert identity.subject == ""
        assert identity.content_type == ""
        assert identity.confidence == 0.0
        assert identity.evidence == ()

    def test_from_dict_rejects_non_dict(self):
        with pytest.raises(TypeError):
            ContentIdentity.from_dict("not a dict")  # type: ignore[arg-type]

    def test_confidence_clamped_and_coerced(self):
        assert ContentIdentity(game="X", confidence=1.7).confidence == 1.0
        assert ContentIdentity(game="X", confidence=-1).confidence == 0.0
        assert ContentIdentity(game="X", confidence="bad").confidence == 0.0  # type: ignore[arg-type]

    def test_is_confident(self):
        assert ContentIdentity(game="X", confidence=0.6).is_confident()
        assert not ContentIdentity(game="X", confidence=0.59).is_confident()
        assert not ContentIdentity(game="", confidence=0.9).is_confident()


class TestClaudeIdentityParsing:
    def test_parses_valid_identity(self):
        identity = ClaudeVisionProvider._parse_identity(
            {
                "game": "Arma Reforger",
                "subject": "night raid",
                "content_type": "gameplay",
                "confidence": 0.9,
                "evidence": ["Reforger HUD"],
            }
        )
        assert identity is not None
        assert identity.game == "Arma Reforger"
        assert identity.confidence == 0.9
        assert identity.evidence == ("Reforger HUD",)

    @pytest.mark.parametrize(
        "raw",
        [
            None,
            "string",
            {},
            {"game": None, "confidence": 0.9},
            {"game": "", "confidence": 0.9},
            {"game": "unknown", "confidence": 0.9},
            {"game": "Unknown Game", "confidence": 0.9},
        ],
    )
    def test_rejects_missing_or_unknown_game(self, raw):
        assert ClaudeVisionProvider._parse_identity(raw) is None

    def test_bad_confidence_becomes_zero(self):
        identity = ClaudeVisionProvider._parse_identity({"game": "X", "confidence": "n/a", "evidence": "oops"})
        assert identity is not None
        assert identity.confidence == 0.0
        assert identity.evidence == ()


class TestHeuristicIdentity:
    def test_from_metadata_game(self):
        identity = derive_heuristic_identity({"game": "Arma Reforger", "title": "Raid"}, "/tmp/v.mp4")
        assert identity is not None
        assert identity.game == "Arma Reforger"
        assert identity.confidence <= 0.3
        assert any("metadata" in item for item in identity.evidence)

    def test_from_filename_when_no_metadata_game(self):
        identity = derive_heuristic_identity({"game": "Unknown Game"}, "/tmp/arma_reforger_2026-08-01_clip.mp4")
        assert identity is not None
        assert "Arma Reforger" in identity.game
        assert identity.confidence <= 0.3
        assert any("filename" in item for item in identity.evidence)

    def test_none_when_nothing_usable(self):
        assert derive_heuristic_identity({"game": ""}, "/tmp/2026-08-01.mp4") is None


class TestPipelineGameResolution:
    @pytest.fixture
    def store(self, tmp_path, monkeypatch) -> PipelineRunStore:
        monkeypatch.setenv("STORAGE_PATH", str(tmp_path / "storage"))
        return PipelineRunStore("identity-test")

    def test_user_game_wins_over_confident_identity(self, store):
        store.put("content_identity", ContentIdentity(game="Wrong Game", confidence=0.95).to_dict())
        assert _resolve_effective_game(store, "User Game") == "User Game"

    def test_confident_identity_used_without_user_game(self, store):
        store.put("content_identity", ContentIdentity(game="Arma Reforger", confidence=0.8).to_dict())
        assert _resolve_effective_game(store, "") == "Arma Reforger"

    def test_threshold_boundary(self, store):
        store.put(
            "content_identity",
            ContentIdentity(game="Arma Reforger", confidence=pipeline_commands.IDENTITY_CONFIDENCE_THRESHOLD).to_dict(),
        )
        assert _resolve_effective_game(store, "") == "Arma Reforger"

    def test_low_confidence_without_user_game_fails(self, store):
        store.put("content_identity", ContentIdentity(game="Maybe Game", confidence=0.3).to_dict())
        with pytest.raises(click.ClickException) as excinfo:
            _resolve_effective_game(store, "")
        message = str(excinfo.value.message)
        assert "--game" in message
        assert "Maybe Game" in message
        assert store.step_status("ANALYZE") == "FAILED"

    def test_no_identity_without_user_game_fails(self, store):
        with pytest.raises(click.ClickException) as excinfo:
            _resolve_effective_game(store, "")
        assert "--game" in str(excinfo.value.message)

    def test_stored_game_survives_resume(self, store):
        store.state["game"] = "Stored Game"
        assert _resolve_effective_game(store, "") == "Stored Game"

    def test_legacy_unknown_game_placeholder_fails(self, store):
        store.state["game"] = "Unknown Game"
        with pytest.raises(click.ClickException):
            _resolve_effective_game(store, "")
