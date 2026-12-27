"""Bounded, read-only authentication diagnosis; no login, rotation or remote write."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import re
import subprocess
import sys
from collections.abc import Sequence

import click

_CHANNEL = re.compile(r"UC[A-Za-z0-9_-]{22}")
_SECRET_NAMES = ("YT_REFRESH_TOKEN", "YT_CLIENT_ID", "YT_CLIENT_SECRET")
_PROVIDERS = {
    "windows-dpapi": "windows-dpapi",
    "windows_dpapi": "windows-dpapi",
    "dpapi": "windows-dpapi",
    "keyring": "keyring",
}
_STATUSES = {
    "CONFIG_PROVIDER_UNSET",
    "CONFIG_PROVIDER_UNSUPPORTED",
    "CONFIG_CREDENTIAL_SET_INVALID",
    "CONFIG_CHANNEL_CONFLICT",
    "CONFIG_EXPECTED_CHANNEL_INVALID",
    "PROVIDER_UNAVAILABLE",
    "CREDENTIALS_MISSING",
    "LOCAL_PRESENT_NOT_AUTHENTICATED",
    "PROVIDER_BACKEND_BLOCKED",
    "PROVIDER_TIMEOUT",
    "NETWORK_TIMEOUT",
    "NETWORK_UNAVAILABLE",
    "REAUTH_REQUIRED",
    "OAUTH_CLIENT_CONFIG_INVALID",
    "OAUTH_REJECTED",
    "QUOTA_EXCEEDED",
    "API_UNAVAILABLE",
    "API_ACCESS_REJECTED",
    "IDENTITY_UNAVAILABLE",
    "WRONG_CHANNEL",
    "IDENTITY_VERIFIED",
    "DEADLINE_EXCEEDED",
    "DIAGNOSTIC_FAILED",
}


def _report(
    status: str,
    provider: str | None = None,
    credential_set: str | None = None,
    present: dict[str, bool] | None = None,
) -> dict:
    return {
        "status": status,
        "provider": provider,
        "credential_set": credential_set,
        "key_suffix": (
            f"_{credential_set}"
            if credential_set not in {None, "1"}
            else ""
            if credential_set == "1"
            else None
        ),
        "present": present or {},
        "missing": [key for key, flag in (present or {}).items() if flag is False],
        "reason": "INVALID_GRANT" if status == "REAUTH_REQUIRED" else None,
        "authenticated": status == "IDENTITY_VERIFIED",
        "relogin_performed": False,
        "credential_rotation_performed": False,
        "remote_write_performed": False,
    }


def _configuration(expected_channel: str | None) -> tuple[str | None, str | None, str | None]:
    if expected_channel is not None and not _CHANNEL.fullmatch(expected_channel):
        return "CONFIG_EXPECTED_CHANNEL_INVALID", None, None
    configured_channel = os.getenv("YOUTUBE_EXPECTED_CHANNEL_ID", "").strip()
    if (
        expected_channel is not None
        and configured_channel
        and configured_channel != expected_channel
    ):
        return "CONFIG_CHANNEL_CONFLICT", None, None
    value = os.getenv("SECRET_PROVIDER", "").strip().lower()
    if not value:
        return "CONFIG_PROVIDER_UNSET", None, None
    provider = _PROVIDERS.get(value)
    if provider is None:
        return "CONFIG_PROVIDER_UNSUPPORTED", None, None
    credential_set = os.getenv("YOUTUBE_CREDENTIAL_SET", "").strip() or "1"
    if credential_set not in {"1", "2", "3", "4"}:
        return "CONFIG_CREDENTIAL_SET_INVALID", provider, None
    # The project's suffix helper intentionally does not strip whitespace:
    # reject a malformed alternate selection rather than falling back to set 1.
    raw_set = os.getenv("YOUTUBE_CREDENTIAL_SET")
    if raw_set is not None and raw_set not in {"", "1", "2", "3", "4"}:
        return "CONFIG_CREDENTIAL_SET_INVALID", provider, None
    return None, provider, credential_set


def _chain(exc: BaseException) -> list[BaseException]:
    rows = []
    seen = set()
    current: BaseException | None = exc
    for _ in range(16):
        if current is None or id(current) in seen:
            break
        rows.append(current)
        seen.add(id(current))
        current = current.__cause__ or current.__context__
    return rows


def classify_failure(exc: BaseException, *, stage: str) -> str:
    """Classify typed errors without returning their message or payload."""
    import socket

    from google.auth.exceptions import RefreshError, TransportError
    from googleapiclient.errors import HttpError
    from requests.exceptions import ConnectionError as RequestsConnectionError
    from requests.exceptions import Timeout as RequestsTimeout

    from src.infrastructure.secrets.keyring_provider import KeyringBackendError, SecretNotFoundError
    from src.infrastructure.secrets.windows_dpapi_provider import WindowsDpapiBackendError
    from src.infrastructure.youtube.youtube_client import QuotaExceededError, TransientYouTubeError

    rows = _chain(exc)
    if any(isinstance(item, SecretNotFoundError) for item in rows):
        return "CREDENTIALS_MISSING"
    if (
        stage == "provider" or any(isinstance(item, WindowsDpapiBackendError) for item in rows)
    ) and any(isinstance(item, (TimeoutError, subprocess.TimeoutExpired)) for item in rows):
        return "PROVIDER_TIMEOUT"
    if any(isinstance(item, (WindowsDpapiBackendError, KeyringBackendError)) for item in rows):
        return "PROVIDER_BACKEND_BLOCKED"
    if stage == "provider":
        return "PROVIDER_UNAVAILABLE"
    if any(
        isinstance(item, (TimeoutError, socket.timeout, RequestsTimeout, subprocess.TimeoutExpired))
        for item in rows
    ):
        return "NETWORK_TIMEOUT"
    for item in rows:
        if isinstance(item, RefreshError):
            if any(
                isinstance(arg, dict) and arg.get("error") == "invalid_grant" for arg in item.args
            ):
                return "REAUTH_REQUIRED"
            if any(
                isinstance(arg, dict)
                and arg.get("error") in {"invalid_client", "unauthorized_client"}
                for arg in item.args
            ):
                return "OAUTH_CLIENT_CONFIG_INVALID"
            return "OAUTH_REJECTED"
    if any(
        isinstance(
            item, (TransportError, socket.gaierror, ConnectionError, RequestsConnectionError)
        )
        for item in rows
    ):
        return "NETWORK_UNAVAILABLE"
    if any(isinstance(item, QuotaExceededError) for item in rows):
        return "QUOTA_EXCEEDED"
    for item in rows:
        if isinstance(item, HttpError):
            status = getattr(item.resp, "status", None)
            if status == 403:
                try:
                    payload = json.loads(item.content)
                    reasons = payload.get("error", {}).get("errors", [])
                    if any(
                        isinstance(row, dict)
                        and row.get("reason") in {"quotaExceeded", "dailyLimitExceeded"}
                        for row in reasons
                    ):
                        return "QUOTA_EXCEEDED"
                except (ValueError, TypeError, AttributeError):
                    pass
            if status in (401, 403):
                return "API_ACCESS_REJECTED"
            if status == 429 or isinstance(status, int) and 500 <= status < 600:
                return "API_UNAVAILABLE"
    if any(isinstance(item, TransientYouTubeError) for item in rows):
        return "API_UNAVAILABLE"
    return "DIAGNOSTIC_FAILED"


def classify_identity(payload: object, expected_channel: str) -> str:
    if not isinstance(payload, dict) or payload.get("nextPageToken"):
        return "IDENTITY_UNAVAILABLE"
    items = payload.get("items")
    if not isinstance(items, list) or len(items) != 1 or not isinstance(items[0], dict):
        return "IDENTITY_UNAVAILABLE"
    observed = items[0].get("id")
    if not isinstance(observed, str) or not _CHANNEL.fullmatch(observed):
        return "IDENTITY_UNAVAILABLE"
    return "IDENTITY_VERIFIED" if observed == expected_channel else "WRONG_CHANNEL"


def keyring_backend_allowed(backend_name: str) -> bool:
    # ChainerBackend can fall through to plaintext even if its first backend
    # is secure; the doctor never tries a chain or known insecure backend.
    return backend_name not in {
        "ChainerBackend",
        "PlaintextKeyring",
        "SimpleKeyring",
        "EnvironKeyring",
    }


async def _diagnose(expected_channel: str | None, local_only: bool) -> dict:
    if not local_only and expected_channel is None:
        return _report("CONFIG_EXPECTED_CHANNEL_INVALID")
    problem, provider_name, cred_set = _configuration(expected_channel)
    if problem:
        return _report(problem, provider_name, cred_set)
    from src.infrastructure.secrets import get_secret_provider
    from src.infrastructure.youtube.youtube_client import YouTubeClient
    from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient, get_credential_suffix

    suffix = get_credential_suffix()
    if suffix != ("" if cred_set == "1" else f"_{cred_set}"):
        return _report("CONFIG_CREDENTIAL_SET_INVALID", provider_name, cred_set)
    present: dict[str, bool] = {}
    try:
        provider = get_secret_provider()
        if provider_name == "keyring":
            import keyring

            if not keyring_backend_allowed(type(keyring.get_keyring()).__name__):
                return _report("PROVIDER_BACKEND_BLOCKED", provider_name, cred_set)
        for name in _SECRET_NAMES:
            present[name] = await provider.exists(name + suffix)
    except Exception as exc:
        return _report(classify_failure(exc, stage="provider"), provider_name, cred_set, present)
    if not all(present.values()):
        return _report("CREDENTIALS_MISSING", provider_name, cred_set, present)
    if local_only:
        return _report("LOCAL_PRESENT_NOT_AUTHENTICATED", provider_name, cred_set, present)
    if expected_channel is None:
        return _report("CONFIG_EXPECTED_CHANNEL_INVALID", provider_name, cred_set, present)
    try:
        credentials = await YouTubeOAuthClient(provider).get_authenticated_service()
        # Only GET the minimal identity; never invoke OAuth login or a writer.
        client = YouTubeClient(credentials)
        response = await asyncio.to_thread(
            client.service.channels().list(part="id", mine=True, maxResults=2).execute
        )
        status = classify_identity(response, expected_channel)
    except Exception as exc:
        status = classify_failure(exc, stage="authenticated_read")
    return _report(status, provider_name, cred_set, present)


def _safe_worker_report(value: object) -> dict:
    # Accept only known keys/enums; never relay arbitrary child stdout.
    if not isinstance(value, dict) or value.get("status") not in _STATUSES:
        return _report("DIAGNOSTIC_FAILED")
    provider = value.get("provider")
    cred_set = value.get("credential_set")
    present = value.get("present")
    if (
        provider not in {None, "windows-dpapi", "keyring"}
        or cred_set not in {None, "1", "2", "3", "4"}
        or not isinstance(present, dict)
        or any(key not in _SECRET_NAMES or type(flag) is not bool for key, flag in present.items())
    ):
        return _report("DIAGNOSTIC_FAILED")
    if value["status"] in {"IDENTITY_VERIFIED", "LOCAL_PRESENT_NOT_AUTHENTICATED"} and (
        provider is None
        or cred_set is None
        or set(present) != set(_SECRET_NAMES)
        or not all(present.values())
    ):
        return _report("DIAGNOSTIC_FAILED")
    return _report(value["status"], provider, cred_set, present)


def run_worker(command: Sequence[str], *, timeout: int) -> dict:
    try:
        result = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return _report("DEADLINE_EXCEEDED")
    except OSError:
        return _report("DIAGNOSTIC_FAILED")
    if result.returncode != 0 or len(result.stdout) > 16384:
        return _report("DIAGNOSTIC_FAILED")
    try:
        return _safe_worker_report(json.loads(result.stdout))
    except (ValueError, TypeError, UnicodeError):
        return _report("DIAGNOSTIC_FAILED")


def local_auth_status(*, timeout: int = 20, expected_channel: str | None = None) -> dict:
    """Shared bounded local diagnosis. No dotenv loading, network or login."""
    problem, provider, cred_set = _configuration(expected_channel)
    if problem:
        return _report(problem, provider, cred_set)
    command = [sys.executable, "-m", "src.interfaces.cli.auth_doctor", "--worker", "--local-only"]
    if expected_channel is not None:
        command.extend(["--expected-channel", expected_channel])
    result = run_worker(command, timeout=timeout)
    if result["status"] == "IDENTITY_VERIFIED":
        return _report("DIAGNOSTIC_FAILED", provider, cred_set)
    if result["provider"] is None:
        return _report(result["status"], provider, cred_set)
    if result["provider"] != provider or result["credential_set"] != cred_set:
        return _report("DIAGNOSTIC_FAILED", provider, cred_set)
    return result


def mode_outcome(status: str, *, local_only: bool) -> tuple[str, bool]:
    expected = "LOCAL_PRESENT_NOT_AUTHENTICATED" if local_only else "IDENTITY_VERIFIED"
    if status in {"LOCAL_PRESENT_NOT_AUTHENTICATED", "IDENTITY_VERIFIED"} and status != expected:
        return "DIAGNOSTIC_FAILED", False
    return status, status == expected


@click.command("auth-doctor")
@click.option("--expected-channel", required=True, help="ID esperado do canal, não conta pessoal.")
@click.option(
    "--local-only", is_flag=True, help="Verifica presença local; não autentica nem chama rede."
)
@click.option("--timeout", type=click.IntRange(1, 120), default=45, show_default=True)
def auth_doctor(expected_channel: str, local_only: bool, timeout: int) -> None:
    """Diagnose the configured credential set without relogin or remote writes."""
    problem, provider, cred_set = _configuration(expected_channel)
    if problem:
        result = _report(problem, provider, cred_set)
    elif local_only:
        result = local_auth_status(timeout=timeout, expected_channel=expected_channel)
    else:
        command = [
            sys.executable,
            "-m",
            "src.interfaces.cli.auth_doctor",
            "--worker",
            "--expected-channel",
            expected_channel,
        ]
        result = run_worker(command, timeout=timeout)
        if result["provider"] is None:
            result = _report(result["status"], provider, cred_set)
        elif result["provider"] != provider or result["credential_set"] != cred_set:
            result = _report("DIAGNOSTIC_FAILED", provider, cred_set)
    status, succeeded = mode_outcome(result["status"], local_only=local_only)
    if status != result["status"]:
        result = _report(status, provider, cred_set)
    click.echo(json.dumps(result, ensure_ascii=False))
    if not succeeded:
        raise click.exceptions.Exit(2)


def register(parent: click.Group) -> None:
    parent.add_command(auth_doctor)


def _worker_main() -> int:
    """Worker only; inherits config from the real CLI. Never loads dotenv."""
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--worker", action="store_true", required=True)
    parser.add_argument("--expected-channel")
    parser.add_argument("--local-only", action="store_true")
    args = parser.parse_args()
    # Scope flags apply only in this worker; no login or scope expansion.
    # The saved grant may already possess other scopes; only GET is performed.
    os.environ["YOUTUBE_OAUTH_MODE"] = "read"
    os.environ["YOUTUBE_OAUTH_INCLUDE_ANALYTICS"] = "0"
    # Legacy SDK and provider loggers sometimes include raw errors. Discard
    # their entire output in this dedicated process; only our envelope exits.
    with open(os.devnull, "w", encoding="utf-8") as sink:
        saved_stdout = os.dup(1)
        saved_stderr = os.dup(2)
        try:
            os.dup2(sink.fileno(), 1)
            os.dup2(sink.fileno(), 2)
            with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
                try:
                    status = asyncio.run(_diagnose(args.expected_channel, args.local_only))
                except Exception:
                    status = _report("DIAGNOSTIC_FAILED")
        finally:
            # Flush preconfigured streams while both descriptors still point
            # to the sink, before restoring the sole protocol output.
            sys.stdout.flush()
            sys.stderr.flush()
            os.dup2(saved_stdout, 1)
            os.dup2(saved_stderr, 2)
            os.close(saved_stdout)
            os.close(saved_stderr)
    print(json.dumps(status, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(_worker_main())
