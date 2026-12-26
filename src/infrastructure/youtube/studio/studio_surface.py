"""Real YouTube Studio operations, gated to what has an actually-verified
selector (P0.2 fix).

`read_shorts_tab` and `get_game_title` are read-only and were ported
directly from `/tmp` scripts the owner ran against the real Studio UI on
2026-11-20 (the evidence lives in
`storage/live_capture/*/studio-restrictions-verified.json`). `set_game_title`
was likewise ported from a real, confirmed save
("Alterações salvas") -- generalized here to take `-GameTitle` as a
parameter instead of the original's hardcoded "Arma Reforger" string, so it
is not tied to one game; that specific generalization has not been
re-exercised live.

`related_video`, `end_screen`, `card`, and `pinned_comment` are NOT
implemented. The module they replace (`studio_editor.py`) claimed all four
through selectors (`ytcp-endscreen-*`, `ytcp-card-*`, `ytcp-comment-input`,
and a `related-video-input` selector that targeted the wrong Studio surface
entirely) that were never checked against the real DOM. Rather than invent
new guesses, each of those four raises `StudioOperationNotVerifiedError`
with the handoff this ordem executiva asks for (§13): what is needed, and
why it isn't done.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from src.infrastructure.youtube.studio.uia_bridge import UiaBridge, UiaBridgeError

_VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")


class StudioSurfaceError(RuntimeError):
    """Raised for a Studio-semantic failure (wrong tab open, element not
    found, save not confirmed) as opposed to a transport failure
    (`UiaBridgeError`, raised by `UiaBridge` itself and left to propagate)."""


class StudioOperationNotVerifiedError(StudioSurfaceError):
    """Raised by an operation whose Studio selectors have not been checked
    against the live UI. This is a handoff marker, not a bug: see the
    class docstring for what each one needs before it can be implemented."""


def _parse_studio_json(output: str, operation: str, *, empty_list: bool = False) -> object:
    try:
        return json.loads(output or "[]" if empty_list else output)
    except json.JSONDecodeError as exc:
        raise StudioSurfaceError(f"could not parse {operation} output as JSON: {output!r}") from exc


def _parse_shorts_tab(output: str) -> list[dict]:
    data = _parse_studio_json(output, "Shorts tab", empty_list=True)
    if not isinstance(data, list) or not all(isinstance(row, dict) for row in data):
        raise StudioSurfaceError("Shorts tab output must be a JSON array of objects")
    return data


def _parse_game_title_object(output: str, operation: str) -> dict:
    data = _parse_studio_json(output, operation)
    if not isinstance(data, dict):
        raise StudioSurfaceError(f"{operation} output must be a JSON object")
    return data


@dataclass
class StudioSurface:
    bridge: UiaBridge

    def read_shorts_tab(self, channel_id: str) -> list[dict]:
        """List the Shorts currently visible in Studio's Shorts tab:
        title, display_duration, privacy, restriction_cell. Read-only;
        requires that tab to already be the active tab in the owner's Edge
        window (this surface never navigates on its own for a read).
        """
        try:
            output = self.bridge.run_script_file("read_shorts_tab", self.bridge.quote(channel_id))
        except UiaBridgeError as exc:
            raise StudioSurfaceError(str(exc)) from exc
        return _parse_shorts_tab(output)

    def get_game_title(self, video_id: str) -> str | None:
        """Read the currently-set game title for `video_id`'s edit page.
        Requires that page to already be open and active in Edge.
        """
        self._require_video_id(video_id)
        try:
            output = self.bridge.run_script_file("game_title", f"{self.bridge.quote(video_id)}")
        except UiaBridgeError as exc:
            raise StudioSurfaceError(str(exc)) from exc
        data = _parse_game_title_object(output, "game title")
        value = data.get("current_game_title")
        if value is None or value == "":
            return None
        if not isinstance(value, str):
            raise StudioSurfaceError("game title must be a string or null")
        return value

    def set_game_title(self, video_id: str, game_title: str, *, human_confirmation: str) -> dict:
        """Set and save the game title on `video_id`'s edit page, which must
        already be open and active in Edge. Requires the exact phrase
        `SET_GAME_TITLE {video_id} {game_title}` to guard against an
        accidental call with the wrong arguments; raises if the save was
        not confirmed by Studio's own "Alterações salvas" indicator.
        """
        self._require_video_id(video_id)
        if not game_title.strip():
            raise StudioSurfaceError("game_title cannot be empty")
        expected = f"SET_GAME_TITLE {video_id} {game_title}"
        if human_confirmation != expected:
            raise StudioSurfaceError(f"explicit confirmation required: {expected!r}")

        try:
            output = self.bridge.run_script_file(
                "game_title",
                f"{self.bridge.quote(video_id)} {self.bridge.quote(game_title)} -Save",
            )
        except UiaBridgeError as exc:
            raise StudioSurfaceError(str(exc)) from exc
        data = _parse_game_title_object(output, "set_game_title")
        if data.get("confirmed_saved") is not True:
            raise StudioSurfaceError(
                f"Studio did not confirm the save for {video_id} "
                "(no 'Alterações salvas' indicator); treat as failed, not applied"
            )
        return data

    def related_video(self, *args, **kwargs):
        raise StudioOperationNotVerifiedError(
            "related_video: only the button and selection dialog were observed. The actual "
            "picker controls, save confirmation, and saved related-video ID readback are not "
            "present in the verified UIA evidence; the operation remains disabled until that "
            "round trip is verified through UI Automation."
        )

    def end_screen(self, *args, **kwargs):
        raise StudioOperationNotVerifiedError(
            "end_screen: no end-screen navigation was present on the inspected Short. That does "
            "not establish long-form support. Open a real long-form video's end-screen editor, "
            "inspect its controls via UI Automation, and verify save plus readback before enabling "
            "this operation."
        )

    def card(self, *args, **kwargs):
        raise StudioOperationNotVerifiedError(
            "card: no cards navigation was present on the inspected Short. Long-form card controls, "
            "the target picker, timing controls, save confirmation, and readback remain unverified. "
            "Inspect a real long-form video through UI Automation before enabling this operation."
        )

    def pinned_comment(self, *args, **kwargs):
        raise StudioOperationNotVerifiedError(
            "pinned_comment: no existing-comment row or pin action has been verified in the active "
            "Studio UI. The old implementation created a new comment, which does not satisfy "
            "pinning an existing owner comment. Inspect an existing comment row, its pin action, "
            "confirmation dialog, and pinned-state readback via UI Automation first."
        )

    def timeline(self, *args, **kwargs):
        raise StudioOperationNotVerifiedError(
            "timeline: the active authenticated Studio timeline editor and its editing controls "
            "have not been inspected through UI Automation in this run. Verify a real video's "
            "timeline controls, preview behavior, save confirmation, and resulting timeline "
            "readback before enabling remote edits."
        )

    @staticmethod
    def _require_video_id(video_id: str) -> None:
        if not _VIDEO_ID.fullmatch(video_id):
            raise StudioSurfaceError(f"not a valid YouTube video id: {video_id!r}")


__all__ = ["StudioSurface", "StudioSurfaceError", "StudioOperationNotVerifiedError"]
