"""Fail-closed YouTube Studio trim automation boundary.

This module deliberately does not own credentials or log in.  A caller supplies an
already authenticated Playwright page.  Preview and Save are separate operations so
tests and dry-runs can never accidentally persist a Studio edit.
"""

from dataclasses import dataclass
from typing import Protocol
from urllib.parse import urlparse


class StudioEditorError(RuntimeError):
    """Raised when a Studio editor safety invariant is not satisfied."""


class StudioPage(Protocol):
    """Small Playwright-compatible surface used by the adapter."""

    @property
    def url(self) -> str: ...

    def screenshot(self, *, path: str, full_page: bool = False) -> object: ...

    def locator(self, selector: str): ...

    def fill(self, selector: str, value: str) -> object: ...


@dataclass(frozen=True)
class StudioCut:
    start_seconds: float
    end_seconds: float
    reason: str

    def __post_init__(self) -> None:
        if self.start_seconds < 0 or self.end_seconds <= self.start_seconds:
            raise ValueError("Studio cut must have a valid positive time range")


@dataclass(frozen=True)
class StudioPreviewReceipt:
    video_id: str
    cuts: tuple[StudioCut, ...]
    screenshot_path: str
    previewed: bool = True


@dataclass(frozen=True)
class RelatedVideoSelection:
    """Configuration for relating a video to another video in Studio."""

    video_id: str
    related_video_id: str

    def __post_init__(self) -> None:
        if self.related_video_id == self.video_id:
            raise StudioEditorError("a video cannot relate to itself")
        if not self.related_video_id:
            raise StudioEditorError("related_video_id cannot be empty")


@dataclass(frozen=True)
class EndScreenConfig:
    """Configuration for end screen elements in Studio."""

    video_id: str
    subscribe_element: bool = True
    playlist_id: str | None = None

    def __post_init__(self) -> None:
        if not self.subscribe_element and not self.playlist_id:
            raise StudioEditorError(
                "end screen must have at least one element (subscribe or playlist)"
            )


@dataclass(frozen=True)
class PinnedComment:
    """Configuration for pinning a comment to a video in Studio."""

    video_id: str
    text: str

    def __post_init__(self) -> None:
        if not self.text or not self.text.strip():
            raise StudioEditorError("comment text cannot be empty or whitespace")
        if len(self.text) > 10000:
            raise StudioEditorError(
                "comment text exceeds YouTube's 10000 character limit"
            )


@dataclass(frozen=True)
class CardInsertion:
    """Configuration for inserting a card into a video in Studio."""

    video_id: str
    card_type: str
    target_video_id: str
    timestamp_seconds: float

    def __post_init__(self) -> None:
        valid_types = {"video", "playlist", "channel", "poll"}
        if self.card_type not in valid_types:
            raise StudioEditorError(
                f"card_type must be one of {valid_types}, got {self.card_type}"
            )
        if self.timestamp_seconds < 0:
            raise StudioEditorError("timestamp_seconds must be non-negative")


class YouTubeStudioEditor:
    """Safety wrapper around an authenticated Playwright Studio page."""

    _ALLOWED_HOST = "studio.youtube.com"
    _SAVE_SELECTOR = "ytcp-button#save"

    def __init__(self, page: StudioPage):
        self.page = page

    def _assert_editor_url(self, video_id: str) -> None:
        parsed = urlparse(self.page.url)
        expected_fragment = f"/video/{video_id}/editor"
        if parsed.scheme != "https" or parsed.hostname != self._ALLOWED_HOST:
            raise StudioEditorError("refusing to operate outside studio.youtube.com")
        if expected_fragment not in parsed.path:
            raise StudioEditorError("page is not the requested video's Studio editor")

    def preview(
        self,
        *,
        video_id: str,
        cuts: list[StudioCut],
        screenshot_path: str,
        dry_run: bool = True,
    ) -> StudioPreviewReceipt:
        """Validate the target and persist preview evidence without clicking Save.

        Timeline manipulation is intentionally delegated to a versioned selector
        implementation.  Until that implementation is verified against the live
        Studio UI, non-dry-run trim manipulation fails closed.
        """
        self._assert_editor_url(video_id)
        if not cuts:
            raise StudioEditorError("at least one cut is required")
        if not dry_run:
            raise StudioEditorError(
                "live Studio timeline manipulation is unavailable until selectors are verified"
            )
        self.page.screenshot(path=screenshot_path, full_page=True)
        return StudioPreviewReceipt(
            video_id=video_id,
            cuts=tuple(cuts),
            screenshot_path=screenshot_path,
        )

    def save(self, receipt: StudioPreviewReceipt, *, human_confirmation: str) -> None:
        """Save only a previously previewed edit with an exact deliberate phrase."""
        self._assert_editor_url(receipt.video_id)
        expected = f"SAVE {receipt.video_id}"
        if not receipt.previewed or human_confirmation != expected:
            raise StudioEditorError(f"explicit confirmation required: {expected}")
        self.page.locator(self._SAVE_SELECTOR).click()

    def set_related_video(
        self, *, video_id: str, related_video_id: str, human_confirmation: str
    ) -> RelatedVideoSelection:
        """Set a related video for the target video with explicit confirmation."""
        self._assert_editor_url(video_id)
        selection = RelatedVideoSelection(video_id=video_id, related_video_id=related_video_id)
        expected = f"SET_RELATED {video_id} {related_video_id}"
        if human_confirmation != expected:
            raise StudioEditorError(f"explicit confirmation required: {expected}")
        self.page.fill("ytcp-video-metadata-editor-advanced related-video-input", related_video_id)
        self.page.locator(self._SAVE_SELECTOR).click()
        return selection

    def configure_end_screen(
        self, *, config: EndScreenConfig, human_confirmation: str
    ) -> EndScreenConfig:
        """Configure end screen elements with explicit confirmation."""
        self._assert_editor_url(config.video_id)
        expected = f"SET_END_SCREEN {config.video_id}"
        if human_confirmation != expected:
            raise StudioEditorError(f"explicit confirmation required: {expected}")
        if config.subscribe_element:
            self.page.locator("ytcp-endscreen-element-subscribe").click()
        if config.playlist_id:
            self.page.fill("ytcp-endscreen-playlist-input", config.playlist_id)
        self.page.locator(self._SAVE_SELECTOR).click()
        return config

    def pin_comment(
        self, *, comment: PinnedComment, human_confirmation: str
    ) -> PinnedComment:
        """Pin a comment to a video with explicit confirmation.

        Note: This operates on the comments page, not the editor timeline,
        so it validates studio.youtube.com/video/{id} presence but not /editor.
        """
        parsed = urlparse(self.page.url)
        if (
            parsed.scheme != "https"
            or parsed.hostname != self._ALLOWED_HOST
            or not parsed.path.startswith(f"/video/{comment.video_id}")
        ):
            raise StudioEditorError("refusing to operate outside studio.youtube.com")
        expected = f"PIN_COMMENT {comment.video_id}"
        if human_confirmation != expected:
            raise StudioEditorError(f"explicit confirmation required: {expected}")
        self.page.fill("ytcp-comment-input", comment.text)
        self.page.locator("ytcp-button#submit-comment").click()
        self.page.locator("ytcp-button#pin-comment").click()
        return comment

    def add_card(
        self, *, card: CardInsertion, human_confirmation: str
    ) -> CardInsertion:
        """Add a card to a video with explicit confirmation."""
        self._assert_editor_url(card.video_id)
        expected = f"ADD_CARD {card.video_id} {card.card_type}"
        if human_confirmation != expected:
            raise StudioEditorError(f"explicit confirmation required: {expected}")
        self.page.locator("ytcp-video-card-type-selector").click()
        self.page.fill("ytcp-card-target-input", card.target_video_id)
        self.page.locator(self._SAVE_SELECTOR).click()
        return card
