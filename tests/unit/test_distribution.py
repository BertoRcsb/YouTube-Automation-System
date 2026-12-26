from __future__ import annotations

from unittest.mock import AsyncMock, Mock

import pytest

from src.application.services.distribution import apply_distribution

pytestmark = pytest.mark.unit


def _fake_client(**overrides):
    client = Mock()
    client.list_playlists = AsyncMock(
        return_value=[{"playlist_id": "PL1", "title": "Arma Reforger PS5"}]
    )
    client.add_to_playlist = AsyncMock(
        return_value={"status": "ADDED", "playlist_id": "PL1", "video_id": "v1"}
    )
    client.insert_comment = AsyncMock(return_value="comment-123")
    client.insert_caption = AsyncMock(return_value={"status": "INSERTED", "caption_id": "cap-1"})
    for key, value in overrides.items():
        setattr(client, key, value)
    return client


@pytest.mark.asyncio
async def test_none_distribution_is_skipped_with_zero_calls():
    client = _fake_client()
    result = await apply_distribution(client, "v1", None)

    assert result.overall_status == "SKIPPED"
    assert result.playlist is None
    assert result.comment is None
    assert result.caption is None
    client.list_playlists.assert_not_called()
    client.add_to_playlist.assert_not_called()
    client.insert_comment.assert_not_called()
    client.insert_caption.assert_not_called()


@pytest.mark.asyncio
async def test_empty_dict_distribution_is_skipped():
    client = _fake_client()
    result = await apply_distribution(client, "v1", {})
    assert result.overall_status == "SKIPPED"


@pytest.mark.asyncio
async def test_all_three_keys_succeed_applied():
    client = _fake_client()
    distribution = {
        "playlist_title": "Arma Reforger PS5",
        "comment_text": "Qual foi o melhor momento?",
        "caption_srt_path": "/tmp/fake.srt",
        "caption_language": "pt-BR",
    }
    result = await apply_distribution(client, "v1", distribution)

    assert result.overall_status == "APPLIED"
    assert result.playlist["status"] == "ADDED"
    assert result.comment == {"status": "ADDED", "comment_id": "comment-123"}
    assert result.caption["status"] == "INSERTED"


@pytest.mark.asyncio
async def test_playlist_not_found_is_error_but_comment_still_applied_partial():
    client = _fake_client()
    client.list_playlists = AsyncMock(
        return_value=[{"playlist_id": "PL1", "title": "Something Else"}]
    )
    distribution = {"playlist_title": "Arma Reforger PS5", "comment_text": "gg"}

    result = await apply_distribution(client, "v1", distribution)

    assert result.playlist["status"] == "ERROR"
    assert result.comment == {"status": "ADDED", "comment_id": "comment-123"}
    assert result.overall_status == "PARTIAL"
    client.add_to_playlist.assert_not_called()


@pytest.mark.asyncio
async def test_comment_exception_is_caught_and_does_not_raise():
    client = _fake_client()
    client.insert_comment = AsyncMock(side_effect=RuntimeError("boom"))
    distribution = {"comment_text": "gg"}

    result = await apply_distribution(client, "v1", distribution)

    assert result.comment["status"] == "ERROR"
    assert result.overall_status == "PARTIAL"
