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
