"""Tests for the real Studio surface (P0.2 fix).

`UiaBridge` is faked here -- no real PowerShell, no real Edge window -- so
these prove the Python-side contract (JSON parsing, confirmation-phrase
enforcement, fail-closed handoffs, save-not-confirmed handling), not that
the bundled `.ps1` scripts' selectors actually match the live Studio DOM.
That can only be confirmed by running them against a real, active Studio
tab (see the module docstrings for what was and wasn't re-verified).
"""

from __future__ import annotations

import json

import pytest

from src.infrastructure.youtube.studio.studio_surface import (
    StudioOperationNotVerifiedError,
    StudioSurface,
    StudioSurfaceError,
)
from src.infrastructure.youtube.studio.uia_bridge import UiaBridgeError


class _FakeBridge:
    """Records every call; returns a canned response or raises."""

    def __init__(self, response: str | None = None, *, error: Exception | None = None):
        self.response = response
        self.error = error
        self.calls: list[tuple[str, str]] = []

    def quote(self, value: str) -> str:
        return "'" + str(value).replace("'", "''") + "'"

    def run_script_file(self, name: str, params: str = "") -> str:
        self.calls.append((name, params))
        if self.error is not None:
            raise self.error
        return self.response or ""


def test_read_shorts_tab_parses_json():
    rows = [
        {"title": "A", "display_duration": "0:07", "privacy": "Privado", "restriction_cell": "—"}
    ]
    bridge = _FakeBridge(response=json.dumps(rows))
    surface = StudioSurface(bridge)

    result = surface.read_shorts_tab("UC_test")

    assert result == rows
    assert bridge.calls == [("read_shorts_tab", "'UC_test'")]


def test_read_shorts_tab_wraps_bridge_error():
    bridge = _FakeBridge(error=UiaBridgeError("Edge Studio window not found"))
    surface = StudioSurface(bridge)

    with pytest.raises(StudioSurfaceError, match="Edge Studio window not found"):
        surface.read_shorts_tab("UC_test")


def test_read_shorts_tab_rejects_non_json_output():
    bridge = _FakeBridge(response="not json")
    surface = StudioSurface(bridge)

    with pytest.raises(StudioSurfaceError, match="could not parse"):
        surface.read_shorts_tab("UC_test")


def test_get_game_title_returns_none_when_empty():
    bridge = _FakeBridge(response=json.dumps({"video_id": "abc12345678", "current_game_title": ""}))
    surface = StudioSurface(bridge)

    assert surface.get_game_title("abc12345678") is None


def test_get_game_title_rejects_invalid_video_id():
    surface = StudioSurface(_FakeBridge())
    with pytest.raises(StudioSurfaceError, match="not a valid YouTube video id"):
        surface.get_game_title("not-a-video-id")


def test_set_game_title_requires_exact_confirmation_phrase():
    surface = StudioSurface(_FakeBridge())
    with pytest.raises(StudioSurfaceError, match="explicit confirmation required"):
        surface.set_game_title("abc12345678", "Arma Reforger", human_confirmation="wrong phrase")


def test_set_game_title_raises_when_studio_does_not_confirm_save():
    bridge = _FakeBridge(
        response=json.dumps(
            {"video_id": "abc12345678", "set_game_title": "Arma Reforger", "confirmed_saved": False}
        )
    )
    surface = StudioSurface(bridge)
    with pytest.raises(StudioSurfaceError, match="did not confirm the save"):
        surface.set_game_title(
            "abc12345678",
            "Arma Reforger",
            human_confirmation="SET_GAME_TITLE abc12345678 Arma Reforger",
        )


def test_set_game_title_succeeds_and_passes_save_flag():
    bridge = _FakeBridge(
        response=json.dumps(
            {"video_id": "abc12345678", "set_game_title": "Gran Turismo 7", "confirmed_saved": True}
        )
    )
    surface = StudioSurface(bridge)

    result = surface.set_game_title(
        "abc12345678",
        "Gran Turismo 7",
        human_confirmation="SET_GAME_TITLE abc12345678 Gran Turismo 7",
    )

    assert result["confirmed_saved"] is True
    name, params = bridge.calls[0]
    assert name == "game_title"
    assert "-Save" in params
    assert "'Gran Turismo 7'" in params


@pytest.mark.parametrize(
    "method", ["related_video", "end_screen", "card", "pinned_comment", "timeline"]
)
def test_unverified_operations_fail_closed_with_a_named_handoff(method):
    surface = StudioSurface(_FakeBridge())
    with pytest.raises(StudioOperationNotVerifiedError):
        getattr(surface, method)()
