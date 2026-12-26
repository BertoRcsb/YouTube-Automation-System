"""Local parser and guard tests using SDK response objects; zero API calls."""

import json

import pytest
from googleapiclient.errors import HttpError
from httplib2 import Response

from src.application.services.retry_policy import RetryCategory
from src.infrastructure.youtube.studio.studio_surface import (
    StudioOperationNotVerifiedError,
    StudioSurface,
    StudioSurfaceError,
    _parse_game_title_object,
    _parse_shorts_tab,
)
from src.infrastructure.youtube.studio.uia_bridge import UiaBridge
from src.infrastructure.youtube.youtube_client import (
    QuotaExceededError,
    TransientYouTubeError,
    YouTubeApiError,
    YouTubeClient,
    _required_comment_thread_id,
)
from src.infrastructure.youtube.youtube_reporting_client import (
    _decode_report_csv,
    _report_job_id,
)


@pytest.mark.parametrize(
    ("status", "reason", "error_type", "category"),
    [
        (403, "quotaExceeded", QuotaExceededError, RetryCategory.RATE_LIMIT),
        (429, "rateLimitExceeded", TransientYouTubeError, RetryCategory.RATE_LIMIT),
        (503, "backendError", TransientYouTubeError, RetryCategory.TRANSIENT),
        (403, "forbidden", YouTubeApiError, RetryCategory.PROVIDER_ERROR),
    ],
)
def test_classifies_actual_google_http_error_objects(status, reason, error_type, category):
    error = HttpError(
        Response({"status": str(status)}),
        json.dumps({"error": {"message": "test", "errors": [{"reason": reason}]}}).encode(),
    )
    classified, result = YouTubeClient._classify_http_error(error)
    assert type(classified) is error_type
    assert result is category


def test_quota_reason_detected_even_after_other_reasons():
    error = HttpError(
        Response({"status": "403"}),
        b'{"error":{"errors":[{"reason":"other"},{"reason":"quotaExceeded"}]}}',
    )
    classified, category = YouTubeClient._classify_http_error(error)
    assert isinstance(classified, QuotaExceededError)
    assert category is RetryCategory.RATE_LIMIT


def test_missing_error_list_does_not_raise_index_error():
    error = HttpError(Response({"status": "403"}), b'{"error":{"errors":[]}}')
    classified, category = YouTubeClient._classify_http_error(error)
    assert type(classified) is YouTubeApiError
    assert category is RetryCategory.PROVIDER_ERROR


@pytest.mark.parametrize("data", [{}, {"id": None}, {"id": 123}, {"id": "  "}, []])
def test_comment_and_report_job_ids_must_be_nonempty_strings(data):
    with pytest.raises(YouTubeApiError, match="thread id"):
        _required_comment_thread_id(data)
    with pytest.raises(ValueError, match="identificador"):
        _report_job_id(data)


def test_valid_ids_and_utf8_csv_are_preserved():
    assert _required_comment_thread_id({"id": "thread_123"}) == "thread_123"
    assert _report_job_id({"id": "job_123"}) == "job_123"
    assert _decode_report_csv("data,impressões\n".encode("utf-8-sig")) == "data,impressões\n"
    with pytest.raises(ValueError, match="bytes"):
        _decode_report_csv("not bytes")


@pytest.mark.parametrize("output", ['{"title":"not an array"}', "[123]", "null", "{"])
def test_shorts_tab_rejects_malformed_output(output):
    with pytest.raises(StudioSurfaceError):
        _parse_shorts_tab(output)


def test_valid_shorts_tab_and_game_title_parse():
    assert _parse_shorts_tab('[{"title":"teste"}]') == [{"title": "teste"}]
    assert _parse_shorts_tab("") == []
    assert _parse_game_title_object('{"confirmed_saved":true}', "game title") == {
        "confirmed_saved": True
    }
    with pytest.raises(StudioSurfaceError):
        _parse_game_title_object("[]", "game title")


def test_studio_rejects_unconfirmed_mutation_before_transport():
    # Real UI bridge instance; guards prevent invocation of its OS transport.
    surface = StudioSurface(UiaBridge())
    with pytest.raises(StudioSurfaceError, match="explicit confirmation"):
        surface.set_game_title("abcdefghijk", "Game", human_confirmation="not approved")
    with pytest.raises(StudioOperationNotVerifiedError):
        surface.related_video()
