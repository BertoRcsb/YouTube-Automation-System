from unittest.mock import Mock

import pytest

from src.infrastructure.youtube.studio_editor import (
    CardInsertion,
    EndScreenConfig,
    PinnedComment,
    RelatedVideoSelection,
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


# Tests for RelatedVideoSelection dataclass
def test_related_video_selection_rejects_same_video():
    with pytest.raises(StudioEditorError, match="cannot relate to itself"):
        RelatedVideoSelection(video_id="abc123", related_video_id="abc123")


def test_related_video_selection_rejects_empty_related_video():
    with pytest.raises(StudioEditorError, match="cannot be empty"):
        RelatedVideoSelection(video_id="abc123", related_video_id="")


def test_related_video_selection_valid():
    selection = RelatedVideoSelection(video_id="abc123", related_video_id="def456")
    assert selection.video_id == "abc123"
    assert selection.related_video_id == "def456"


# Tests for set_related_video method
def test_set_related_video_requires_exact_confirmation():
    page = _page()
    editor = YouTubeStudioEditor(page)
    with pytest.raises(StudioEditorError, match="explicit confirmation"):
        editor.set_related_video(
            video_id="abc123", related_video_id="def456", human_confirmation="yes"
        )
    page.locator.assert_not_called()
    page.fill.assert_not_called()


def test_set_related_video_rejects_non_studio_origin():
    page = _page()
    page.url = "https://example.com/video/abc123/editor"
    editor = YouTubeStudioEditor(page)
    with pytest.raises(StudioEditorError, match="outside"):
        editor.set_related_video(
            video_id="abc123",
            related_video_id="def456",
            human_confirmation="SET_RELATED abc123 def456",
        )


def test_set_related_video_succeeds_with_confirmation():
    page = _page()
    editor = YouTubeStudioEditor(page)
    selection = editor.set_related_video(
        video_id="abc123",
        related_video_id="def456",
        human_confirmation="SET_RELATED abc123 def456",
    )
    assert selection.video_id == "abc123"
    assert selection.related_video_id == "def456"
    page.fill.assert_called_once_with(
        "ytcp-video-metadata-editor-advanced related-video-input", "def456"
    )
    page.locator.assert_called_once_with("ytcp-button#save")
    page.locator.return_value.click.assert_called_once_with()


# Tests for EndScreenConfig dataclass
def test_end_screen_config_requires_at_least_one_element():
    with pytest.raises(StudioEditorError, match="at least one element"):
        EndScreenConfig(video_id="abc123", subscribe_element=False, playlist_id=None)


def test_end_screen_config_valid_with_subscribe():
    config = EndScreenConfig(video_id="abc123", subscribe_element=True, playlist_id=None)
    assert config.video_id == "abc123"
    assert config.subscribe_element is True
    assert config.playlist_id is None


def test_end_screen_config_valid_with_playlist():
    config = EndScreenConfig(
        video_id="abc123", subscribe_element=False, playlist_id="playlist123"
    )
    assert config.playlist_id == "playlist123"


def test_end_screen_config_valid_with_both():
    config = EndScreenConfig(
        video_id="abc123", subscribe_element=True, playlist_id="playlist123"
    )
    assert config.subscribe_element is True
    assert config.playlist_id == "playlist123"


# Tests for configure_end_screen method
def test_configure_end_screen_requires_exact_confirmation():
    page = _page()
    editor = YouTubeStudioEditor(page)
    config = EndScreenConfig(video_id="abc123", subscribe_element=True)
    with pytest.raises(StudioEditorError, match="explicit confirmation"):
        editor.configure_end_screen(config=config, human_confirmation="yes")
    page.locator.assert_not_called()
    page.fill.assert_not_called()


def test_configure_end_screen_rejects_non_studio_origin():
    page = _page()
    page.url = "https://example.com/video/abc123/editor"
    editor = YouTubeStudioEditor(page)
    config = EndScreenConfig(video_id="abc123", subscribe_element=True)
    with pytest.raises(StudioEditorError, match="outside"):
        editor.configure_end_screen(
            config=config, human_confirmation="SET_END_SCREEN abc123"
        )


def test_configure_end_screen_with_subscribe_only():
    page = _page()
    editor = YouTubeStudioEditor(page)
    config = EndScreenConfig(video_id="abc123", subscribe_element=True)
    result = editor.configure_end_screen(
        config=config, human_confirmation="SET_END_SCREEN abc123"
    )
    assert result == config
    page.locator.assert_any_call("ytcp-endscreen-element-subscribe")
    page.locator.assert_any_call("ytcp-button#save")
    assert page.locator.call_count == 2
    assert page.fill.call_count == 0


def test_configure_end_screen_with_playlist_only():
    page = _page()
    editor = YouTubeStudioEditor(page)
    config = EndScreenConfig(
        video_id="abc123", subscribe_element=False, playlist_id="playlist123"
    )
    result = editor.configure_end_screen(
        config=config, human_confirmation="SET_END_SCREEN abc123"
    )
    assert result == config
    page.fill.assert_called_once_with("ytcp-endscreen-playlist-input", "playlist123")
    page.locator.assert_called_once_with("ytcp-button#save")


def test_configure_end_screen_with_both_elements():
    page = _page()
    editor = YouTubeStudioEditor(page)
    config = EndScreenConfig(
        video_id="abc123", subscribe_element=True, playlist_id="playlist123"
    )
    result = editor.configure_end_screen(
        config=config, human_confirmation="SET_END_SCREEN abc123"
    )
    assert result == config
    page.fill.assert_called_once_with("ytcp-endscreen-playlist-input", "playlist123")
    page.locator.assert_any_call("ytcp-endscreen-element-subscribe")
    page.locator.assert_any_call("ytcp-button#save")


# Tests for PinnedComment dataclass
def test_pinned_comment_rejects_empty_text():
    with pytest.raises(StudioEditorError, match="cannot be empty"):
        PinnedComment(video_id="abc123", text="")


def test_pinned_comment_rejects_whitespace_only():
    with pytest.raises(StudioEditorError, match="cannot be empty"):
        PinnedComment(video_id="abc123", text="   \t\n  ")


def test_pinned_comment_rejects_text_over_10000_chars():
    long_text = "a" * 10001
    with pytest.raises(StudioEditorError, match="10000 character limit"):
        PinnedComment(video_id="abc123", text=long_text)


def test_pinned_comment_accepts_10000_chars():
    text_10000 = "a" * 10000
    comment = PinnedComment(video_id="abc123", text=text_10000)
    assert len(comment.text) == 10000


def test_pinned_comment_valid():
    comment = PinnedComment(video_id="abc123", text="Great video!")
    assert comment.video_id == "abc123"
    assert comment.text == "Great video!"


# Tests for pin_comment method
def test_pin_comment_requires_exact_confirmation():
    page = Mock()
    page.url = "https://studio.youtube.com/video/abc123/comments"
    editor = YouTubeStudioEditor(page)
    comment = PinnedComment(video_id="abc123", text="Great video!")
    with pytest.raises(StudioEditorError, match="explicit confirmation"):
        editor.pin_comment(comment=comment, human_confirmation="yes")
    page.locator.assert_not_called()
    page.fill.assert_not_called()


def test_pin_comment_rejects_non_studio_origin():
    page = Mock()
    page.url = "https://example.com/video/abc123/comments"
    editor = YouTubeStudioEditor(page)
    comment = PinnedComment(video_id="abc123", text="Great video!")
    with pytest.raises(StudioEditorError, match="outside"):
        editor.pin_comment(
            comment=comment, human_confirmation="PIN_COMMENT abc123"
        )


def test_pin_comment_rejects_wrong_video_id_in_url():
    page = Mock()
    page.url = "https://studio.youtube.com/video/other123/comments"
    editor = YouTubeStudioEditor(page)
    comment = PinnedComment(video_id="abc123", text="Great video!")
    with pytest.raises(StudioEditorError, match="outside"):
        editor.pin_comment(
            comment=comment, human_confirmation="PIN_COMMENT abc123"
        )


def test_pin_comment_succeeds_on_comments_page():
    page = Mock()
    page.url = "https://studio.youtube.com/video/abc123/comments"
    editor = YouTubeStudioEditor(page)
    comment = PinnedComment(video_id="abc123", text="Great video!")
    result = editor.pin_comment(
        comment=comment, human_confirmation="PIN_COMMENT abc123"
    )
    assert result == comment
    page.fill.assert_called_once_with("ytcp-comment-input", "Great video!")
    assert page.locator.call_count == 2
    page.locator.assert_any_call("ytcp-button#submit-comment")
    page.locator.assert_any_call("ytcp-button#pin-comment")


# Tests for CardInsertion dataclass
def test_card_insertion_rejects_invalid_card_type():
    with pytest.raises(StudioEditorError, match="card_type must be one of"):
        CardInsertion(
            video_id="abc123",
            card_type="invalid",
            target_video_id="def456",
            timestamp_seconds=10.0,
        )


def test_card_insertion_rejects_negative_timestamp():
    with pytest.raises(StudioEditorError, match="must be non-negative"):
        CardInsertion(
            video_id="abc123",
            card_type="video",
            target_video_id="def456",
            timestamp_seconds=-1.0,
        )


def test_card_insertion_accepts_zero_timestamp():
    card = CardInsertion(
        video_id="abc123",
        card_type="video",
        target_video_id="def456",
        timestamp_seconds=0.0,
    )
    assert card.timestamp_seconds == 0.0


def test_card_insertion_valid_video_type():
    card = CardInsertion(
        video_id="abc123",
        card_type="video",
        target_video_id="def456",
        timestamp_seconds=10.5,
    )
    assert card.card_type == "video"


def test_card_insertion_valid_all_types():
    for card_type in ["video", "playlist", "channel", "poll"]:
        card = CardInsertion(
            video_id="abc123",
            card_type=card_type,
            target_video_id="def456",
            timestamp_seconds=5.0,
        )
        assert card.card_type == card_type


# Tests for add_card method
def test_add_card_requires_exact_confirmation():
    page = _page()
    editor = YouTubeStudioEditor(page)
    card = CardInsertion(
        video_id="abc123",
        card_type="video",
        target_video_id="def456",
        timestamp_seconds=10.0,
    )
    with pytest.raises(StudioEditorError, match="explicit confirmation"):
        editor.add_card(card=card, human_confirmation="yes")
    page.locator.assert_not_called()
    page.fill.assert_not_called()


def test_add_card_rejects_non_studio_origin():
    page = _page()
    page.url = "https://example.com/video/abc123/editor"
    editor = YouTubeStudioEditor(page)
    card = CardInsertion(
        video_id="abc123",
        card_type="video",
        target_video_id="def456",
        timestamp_seconds=10.0,
    )
    with pytest.raises(StudioEditorError, match="outside"):
        editor.add_card(
            card=card, human_confirmation="ADD_CARD abc123 video"
        )


def test_add_card_succeeds_with_confirmation():
    page = _page()
    editor = YouTubeStudioEditor(page)
    card = CardInsertion(
        video_id="abc123",
        card_type="video",
        target_video_id="def456",
        timestamp_seconds=10.0,
    )
    result = editor.add_card(
        card=card, human_confirmation="ADD_CARD abc123 video"
    )
    assert result == card
    page.locator.assert_any_call("ytcp-video-card-type-selector")
    page.fill.assert_called_once_with("ytcp-card-target-input", "def456")
    page.locator.assert_any_call("ytcp-button#save")


def test_add_card_all_card_types():
    for card_type in ["video", "playlist", "channel", "poll"]:
        page = _page()
        editor = YouTubeStudioEditor(page)
        card = CardInsertion(
            video_id="abc123",
            card_type=card_type,
            target_video_id="def456",
            timestamp_seconds=5.0,
        )
        result = editor.add_card(
            card=card, human_confirmation=f"ADD_CARD abc123 {card_type}"
        )
        assert result.card_type == card_type
