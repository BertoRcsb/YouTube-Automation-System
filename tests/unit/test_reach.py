"""Tests for the YouTube Reporting API reach client and the reach ledger helpers (no network)."""

import asyncio
import json
from datetime import UTC, date, datetime

import httplib2
import pytest
from googleapiclient.errors import HttpError

from src.application.services.learning import reach
from src.application.services.learning.ledger_store import load_ledger, record_observation
from src.infrastructure.youtube.youtube_reporting_client import (
    DEFAULT_ACTIVATION_URL,
    ReportingApiDisabled,
    YouTubeReportingClient,
)

SAMPLE_CSV = (
    "date,channel_id,video_id,video_thumbnail_impressions,video_thumbnail_impressions_ctr\n"
    "20261201,UC1,vid1,1000,0.05\n"
    "20261201,UC1,vid1,500,0.03\n"
    "20261201,UC1,vid2,,\n"
    "20261202,UC1,vid1,200,0.1\n"
    "20261202,UC1,,100,0.1\n"
)


class _Req:
    def __init__(self, result):
        self._result = result

    def execute(self):
        if isinstance(self._result, Exception):
            raise self._result
        return self._result


class FakeJobs:
    def __init__(self, existing=(), error=None):
        self.existing = list(existing)
        self.error = error
        self.created = []

    def list(self, **_):
        return _Req(self.error or {"jobs": self.existing})

    def create(self, body):
        self.created.append(body)
        return _Req({"id": "job-created", "reportTypeId": body["reportTypeId"]})


class FakeReports:
    def __init__(self, pages):
        self.pages = list(pages)
        self.calls = []

    def list(self, **params):
        self.calls.append(params)
        return _Req(self.pages.pop(0))


class FakeService:
    def __init__(self, jobs=None, reports=None):
        self._jobs = jobs or FakeJobs()
        self._reports = reports or FakeReports([{"reports": []}])

    def jobs(self):
        return self._jobs

    def reports(self):
        return self._reports


class FakeResponse:
    def __init__(self, content):
        self.content = content

    def raise_for_status(self):
        return None


class FakeSession:
    def __init__(self, body):
        self.body = body
        self.urls = []

    def get(self, url, timeout=None):
        self.urls.append(url)
        return FakeResponse(self.body)


def make_http_error(status, content: bytes) -> HttpError:
    return HttpError(httplib2.Response({"status": status}), content)


DISABLED_BODY = json.dumps(
    {
        "error": {
            "code": 403,
            "message": (
                "YouTube Reporting API has not been used in project 123 before or it is disabled. "
                "Enable it by visiting https://console.developers.google.com/apis/api/"
                "youtubereporting.googleapis.com/overview?project=123 then retry."
            ),
            "errors": [{"reason": "accessNotConfigured"}],
        }
    }
).encode()


# ---------- parse_reach_csv ----------


def test_parse_aggregates_repeated_lines_and_keeps_missing_as_none():
    rows = {(r["date"], r["video_id"]): r for r in reach.parse_reach_csv(SAMPLE_CSV)}

    assert set(rows) == {("2026-12-01", "vid1"), ("2026-12-01", "vid2"), ("2026-12-02", "vid1")}
    day1 = rows[("2026-12-01", "vid1")]
    assert day1["impressions"] == 1500
    assert day1["ctr"] == pytest.approx((1000 * 0.05 + 500 * 0.03) / 1500)
    assert rows[("2026-12-01", "vid2")] == {
        "date": "2026-12-01",
        "video_id": "vid2",
        "impressions": None,
        "ctr": None,
    }
    assert rows[("2026-12-02", "vid1")]["impressions"] == 200


def test_parse_tolerates_missing_and_extra_columns():
    text = "date,video_id,extra,video_thumbnail_impressions\n20261201,vX,zzz,7\n"

    assert reach.parse_reach_csv(text) == [
        {"date": "2026-12-01", "video_id": "vX", "impressions": 7, "ctr": None},
    ]


def test_parse_empty_or_header_only_returns_empty_list():
    assert reach.parse_reach_csv("") == []
    assert reach.parse_reach_csv(SAMPLE_CSV.splitlines()[0] + "\n") == []


# ---------- record_reach / ctr_by_video ----------


def test_record_reach_writes_channel_performance_and_is_idempotent(tmp_path):
    rows = reach.parse_reach_csv(SAMPLE_CSV)

    assert reach.record_reach(rows, tmp_path) == 4  # vid1 x 2 dias x 2 métricas; vid2 sem valor
    assert reach.record_reach(rows, tmp_path) == 0

    ledger = load_ledger("channel_performance", base_dir=tmp_path)
    observations = ledger["reach:vid1:impressions"]["observations"]
    assert [o["value"] for o in observations] == [1500, 200]
    assert observations[0]["dimensions"] == {"date": "2026-12-01"}
    assert observations[0]["source"] == "youtube_reporting_reach"
    assert "reach:vid2:impressions" not in ledger


def test_ctr_by_video_weights_by_impressions_and_filters_period(tmp_path):
    reach.record_reach(reach.parse_reach_csv(SAMPLE_CSV), tmp_path)

    both = reach.ctr_by_video(tmp_path, "2026-12-01", "2026-12-02")
    assert both == {"vid1": {"impressions": 1700, "ctr_ponderado": pytest.approx(0.05)}}

    only_day2 = reach.ctr_by_video(tmp_path, date(2026, 12, 2), date(2026, 12, 2))
    assert only_day2 == {"vid1": {"impressions": 200, "ctr_ponderado": pytest.approx(0.1)}}


def test_ctr_by_video_ignores_other_keys_and_returns_none_without_weight(tmp_path):
    record_observation(
        "channel_performance", "other:key", value=5, source="x", evidence_id="e1", base_dir=tmp_path
    )
    record_observation(
        "channel_performance",
        "reach:vid9:impressions",
        value=0,
        source="youtube_reporting_reach",
        evidence_id="reach:vid9:2026-12-03:impressions",
        dimensions={"date": "2026-12-03"},
        observed_at=datetime(2026, 12, 3, tzinfo=UTC),
        base_dir=tmp_path,
    )

    assert reach.ctr_by_video(tmp_path, "2026-12-01", "2026-12-31") == {
        "vid9": {"impressions": 0, "ctr_ponderado": None},
    }


# ---------- YouTubeReportingClient (serviço e sessão falsos) ----------


def test_ensure_job_returns_existing_without_creating():
    jobs = FakeJobs(existing=[{"id": "job-1", "reportTypeId": "channel_reach_basic_a1"}])
    client = YouTubeReportingClient(service=FakeService(jobs=jobs), session=FakeSession(b""))

    assert asyncio.run(client.ensure_job()) == "job-1"
    assert jobs.created == []


def test_ensure_job_creates_when_missing():
    jobs = FakeJobs(existing=[{"id": "x", "reportTypeId": "outro_relatorio"}])
    client = YouTubeReportingClient(service=FakeService(jobs=jobs), session=FakeSession(b""))

    assert asyncio.run(client.ensure_job()) == "job-created"
    assert jobs.created[0]["reportTypeId"] == "channel_reach_basic_a1"


def test_ensure_job_raises_reporting_api_disabled_with_activation_url():
    jobs = FakeJobs(error=make_http_error(403, DISABLED_BODY))
    client = YouTubeReportingClient(service=FakeService(jobs=jobs), session=FakeSession(b""))

    with pytest.raises(ReportingApiDisabled) as info:
        asyncio.run(client.ensure_job())
    assert info.value.activation_url == (
        "https://console.developers.google.com/apis/api/youtubereporting.googleapis.com/overview?project=123"
    )


def test_disabled_without_link_uses_default_activation_url():
    jobs = FakeJobs(error=make_http_error(403, b'{"error":{"message":"accessNotConfigured"}}'))
    client = YouTubeReportingClient(service=FakeService(jobs=jobs), session=FakeSession(b""))

    with pytest.raises(ReportingApiDisabled) as info:
        asyncio.run(client.ensure_job())
    assert info.value.activation_url == DEFAULT_ACTIVATION_URL


def test_other_403_is_not_mapped_to_disabled():
    jobs = FakeJobs(error=make_http_error(403, b'{"error":{"message":"forbidden"}}'))
    client = YouTubeReportingClient(service=FakeService(jobs=jobs), session=FakeSession(b""))

    with pytest.raises(HttpError):
        asyncio.run(client.ensure_job())


def test_list_reports_follows_pages_and_passes_created_after():
    reports = FakeReports(
        [
            {"reports": [{"id": "r1"}], "nextPageToken": "p2"},
            {"reports": [{"id": "r2"}]},
        ]
    )
    client = YouTubeReportingClient(service=FakeService(reports=reports), session=FakeSession(b""))

    result = asyncio.run(
        client.list_reports("job-1", created_after=datetime(2026, 12, 1, tzinfo=UTC))
    )

    assert [r["id"] for r in result] == ["r1", "r2"]
    assert reports.calls[0] == {"jobId": "job-1", "createdAfter": "2026-12-01T00:00:00+00:00"}
    assert reports.calls[1] == {
        "jobId": "job-1",
        "createdAfter": "2026-12-01T00:00:00+00:00",
        "pageToken": "p2",
    }


def test_download_uses_session_and_strips_bom():
    session = FakeSession("﻿date,video_id\n20261201,v\n".encode())
    client = YouTubeReportingClient(service=FakeService(), session=session)
    url = "https://example.test/report.csv"

    text = asyncio.run(client.download({"downloadUrl": url}))

    assert text == "date,video_id\n20261201,v\n"
    assert session.urls == [url]


def test_download_without_session_or_credentials_raises():
    client = YouTubeReportingClient(service=FakeService())

    with pytest.raises(RuntimeError):
        asyncio.run(client.download({"downloadUrl": "https://example.test/x.csv"}))
