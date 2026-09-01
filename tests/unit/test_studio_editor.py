from unittest.mock import Mock

import pytest

from src.infrastructure.youtube.studio_editor import (
    StudioCut,
    StudioEditorError,
    StudioPreviewReceipt,
    YouTubeStudioEditor,
)


def _page(video_id: str = "abc123") -> Mock:
    page = Mock()
    page.url = f"https://studio.youtube.com/video/{video_id}/editor"
    return page


def test_preview_dry_run_captures_evidence_and_never_saves():
    page = _page()
    editor = YouTubeStudioEditor(page)
    receipt = editor.preview(
        video_id="abc123",
        cuts=[StudioCut(10, 20, "loading screen")],
        screenshot_path="preview.png",
    )
    assert receipt.previewed is True
    page.screenshot.assert_called_once_with(path="preview.png", full_page=True)
    page.locator.assert_not_called()


def test_save_requires_exact_human_confirmation():
    page = _page()
    editor = YouTubeStudioEditor(page)
    receipt = StudioPreviewReceipt("abc123", (StudioCut(10, 20, "wait"),), "p.png")
    with pytest.raises(StudioEditorError, match="explicit confirmation"):
        editor.save(receipt, human_confirmation="yes")
    page.locator.assert_not_called()


def test_save_clicks_only_after_matching_confirmation():
    page = _page()
    editor = YouTubeStudioEditor(page)
    receipt = StudioPreviewReceipt("abc123", (StudioCut(10, 20, "wait"),), "p.png")
    editor.save(receipt, human_confirmation="SAVE abc123")
    page.locator.assert_called_once_with("ytcp-button#save")
    page.locator.return_value.click.assert_called_once_with()


def test_editor_rejects_non_studio_origin():
    page = _page()
    page.url = "https://example.com/video/abc123/editor"
    editor = YouTubeStudioEditor(page)
    with pytest.raises(StudioEditorError, match="outside"):
        editor.preview(
            video_id="abc123",
            cuts=[StudioCut(1, 2, "wait")],
            screenshot_path="preview.png",
        )


def test_live_preview_fails_closed_until_selectors_are_verified():
    editor = YouTubeStudioEditor(_page())
    with pytest.raises(StudioEditorError, match="selectors are verified"):
        editor.preview(
            video_id="abc123",
            cuts=[StudioCut(1, 2, "wait")],
            screenshot_path="preview.png",
            dry_run=False,
        )
