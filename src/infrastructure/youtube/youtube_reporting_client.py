"""YouTube Reporting API client for the channel_reach_basic_a1 report (impressions and CTR)."""

from __future__ import annotations

import asyncio
import re
from datetime import datetime

from google.auth.transport.requests import AuthorizedSession
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

REPORT_TYPE = "channel_reach_basic_a1"
DEFAULT_ACTIVATION_URL = (
    "https://console.cloud.google.com/apis/library/youtubereporting.googleapis.com"
)
_ACTIVATION_RE = re.compile(
    r"https://console\.developers\.google\.com/apis/api/youtubereporting\.googleapis\.com/overview\?project=[^\s\"'\\,)<>]*"
)


class ReportingApiDisabled(Exception):  # noqa: N818 - nome fixado pelo brief da T2
    """The YouTube Reporting API is not enabled for the project; carries the activation URL."""

    def __init__(self, message: str, activation_url: str = DEFAULT_ACTIVATION_URL):
        super().__init__(message)
        self.activation_url = activation_url


def _disabled_error(exc: HttpError) -> ReportingApiDisabled | None:
    """Return ReportingApiDisabled when the 403 says the API is off, otherwise None."""
    if str(getattr(exc.resp, "status", "")) != "403":
        return None
    content = exc.content
    body = content.decode("utf-8", "replace") if isinstance(content, bytes) else str(content or "")
    text = f"{exc}\n{body}"
    if "accessNotConfigured" not in text and "has not been used" not in text:
        return None
    match = _ACTIVATION_RE.search(text)
    url = match.group(0) if match else DEFAULT_ACTIVATION_URL
    return ReportingApiDisabled(
        "YouTube Reporting API desativada no projeto. Ative-a na URL indicada e tente de novo.",
        activation_url=url,
    )


def _report_job_id(response: object) -> str:
    value = response.get("id") if isinstance(response, dict) else None
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Resposta da API Reporting sem identificador válido do job")
    return value


def _decode_report_csv(content: object) -> str:
    if not isinstance(content, bytes):
        raise ValueError("Resposta CSV da API Reporting não contém bytes")
    return content.decode("utf-8-sig")


class YouTubeReportingClient:
    """Thin wrapper over youtubereporting v1 plus the authorized CSV download."""

    def __init__(self, credentials=None, *, service=None, session=None):
        """
        Args:
            credentials: google.oauth2.credentials.Credentials (used to build the service and session).
            service: Optional injected service object (tests). Built from credentials when None.
            session: Optional injected HTTP session with ``.get(url, timeout=...)`` (tests).
        """
        self.credentials = credentials
        self._service = (
            service
            if service is not None
            else build("youtubereporting", "v1", credentials=credentials)
        )
        if session is None and credentials is not None:
            session = AuthorizedSession(credentials)
        self._session = session

    async def ensure_job(self, report_type: str = REPORT_TYPE) -> str:
        """Return the id of the reporting job for ``report_type``, creating it only if missing."""
        return await asyncio.to_thread(self._ensure_job_sync, report_type)

    def _ensure_job_sync(self, report_type: str) -> str:
        try:
            jobs = self._service.jobs()
            for job in jobs.list().execute().get("jobs", []):
                if job.get("reportTypeId") == report_type:
                    return _report_job_id(job)
            created = jobs.create(
                body={"reportTypeId": report_type, "name": f"{report_type} (spec 018)"}
            ).execute()
            return _report_job_id(created)
        except HttpError as exc:
            disabled = _disabled_error(exc)
            if disabled is None:
                raise
            raise disabled from exc

    async def list_reports(
        self, job_id: str, created_after: str | datetime | None = None
    ) -> list[dict]:
        """List every report of a job, optionally only those created after an RFC 3339 instant."""
        if isinstance(created_after, datetime):
            created_after = created_after.isoformat()
        return await asyncio.to_thread(self._list_reports_sync, job_id, created_after)

    def _list_reports_sync(self, job_id: str, created_after: str | None) -> list[dict]:
        reports: list[dict] = []
        page_token: str | None = None
        try:
            while True:
                params: dict = {"jobId": job_id}
                if created_after:
                    params["createdAfter"] = created_after
                if page_token:
                    params["pageToken"] = page_token
                response = self._service.reports().list(**params).execute()
                reports.extend(response.get("reports", []))
                page_token = response.get("nextPageToken")
                if not page_token:
                    return reports
        except HttpError as exc:
            disabled = _disabled_error(exc)
            if disabled is None:
                raise
            raise disabled from exc

    async def download(self, report: dict) -> str:
        """Download a report's CSV from its ``downloadUrl`` with the account credentials."""
        url = report.get("downloadUrl")
        if not url:
            raise ValueError("relatório sem downloadUrl")
        return await asyncio.to_thread(self._download_sync, url)

    def _download_sync(self, url: str) -> str:
        if self._session is None:
            raise RuntimeError("download precisa de credentials ou de session")
        response = self._session.get(url, timeout=120)
        response.raise_for_status()
        return _decode_report_csv(response.content)
