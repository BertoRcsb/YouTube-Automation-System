"""Offline tests for the real auth-doctor CLI and bounded subprocess boundary."""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest
from click.testing import CliRunner
from google.auth.exceptions import RefreshError, TransportError
from googleapiclient.errors import HttpError
from httplib2 import Response

from src.infrastructure.secrets.windows_dpapi_provider import WindowsDpapiBackendError
from src.interfaces.cli.auth_doctor import (
    classify_failure,
    classify_identity,
    keyring_backend_allowed,
    mode_outcome,
    run_worker,
)
from src.interfaces.cli.main import cli

CHANNEL = "UC6nfEaEIdeBvJzt_jTfE0Dw"
OTHER = "UC0000000000000000000000"


@pytest.mark.parametrize(
    "env,status",
    [
        ({"SECRET_PROVIDER": None}, "CONFIG_PROVIDER_UNSET"),
        ({"SECRET_PROVIDER": "gcp"}, "CONFIG_PROVIDER_UNSUPPORTED"),
        (
            {"SECRET_PROVIDER": "windows-dpapi", "YOUTUBE_CREDENTIAL_SET": "5"},
            "CONFIG_CREDENTIAL_SET_INVALID",
        ),
        (
            {"SECRET_PROVIDER": "windows-dpapi", "YOUTUBE_CREDENTIAL_SET": " 2 "},
            "CONFIG_CREDENTIAL_SET_INVALID",
        ),
        (
            {"SECRET_PROVIDER": "windows-dpapi", "YOUTUBE_EXPECTED_CHANNEL_ID": OTHER},
            "CONFIG_CHANNEL_CONFLICT",
        ),
    ],
)
def test_real_cli_local_refuses_invalid_configuration(env, status):
    fixture = {
        "SECRET_PROVIDER": None,
        "YOUTUBE_EXPECTED_CHANNEL_ID": CHANNEL,
        "YOUTUBE_CREDENTIAL_SET": "1",
        **env,
    }
    result = CliRunner().invoke(
        cli, ["auth-doctor", "--expected-channel", CHANNEL, "--local-only"], env=fixture
    )
    assert result.exit_code == 2
    report = json.loads(result.output)
    assert report["status"] == status
    assert not report["authenticated"]
    assert not report["relogin_performed"]
    assert not report["remote_write_performed"]


def test_worker_isolated_fixture_does_not_load_real_dotenv():
    env = dict(
        os.environ,
        SECRET_PROVIDER="gcp",
        YOUTUBE_CREDENTIAL_SET="1",
        YOUTUBE_EXPECTED_CHANNEL_ID=CHANNEL,
    )
    result = subprocess.run(
        [sys.executable, "-m", "src.interfaces.cli.auth_doctor", "--worker", "--local-only"],
        env=env,
        capture_output=True,
        timeout=20,
        check=True,
    )
    assert json.loads(result.stdout)["status"] == "CONFIG_PROVIDER_UNSUPPORTED"
    assert not result.stderr


def test_worker_deadline_is_not_relogin():
    result = run_worker([sys.executable, "-c", "import time; time.sleep(3)"], timeout=1)
    assert result["status"] == "DEADLINE_EXCEEDED"
    assert not result["relogin_performed"]


def test_worker_never_relays_raw_child_output():
    result = run_worker([sys.executable, "-c", "print('synthetic-secret-sentinel')"], timeout=10)
    assert result["status"] == "DIAGNOSTIC_FAILED"
    assert "synthetic-secret-sentinel" not in repr(result)


def test_worker_strips_unrecognized_fields_even_with_valid_envelope():
    child = "import json; print(json.dumps({'status':'LOCAL_PRESENT_NOT_AUTHENTICATED','provider':'windows-dpapi','credential_set':'3','present':{'YT_REFRESH_TOKEN':True,'YT_CLIENT_ID':True,'YT_CLIENT_SECRET':True},'raw_secret':'synthetic-secret'}))"
    result = run_worker([sys.executable, "-c", child], timeout=10)
    assert result["status"] == "LOCAL_PRESENT_NOT_AUTHENTICATED"
    assert result["key_suffix"] == "_3"
    assert "raw_secret" not in result
    assert "synthetic-secret" not in repr(result)


def test_structured_invalid_grant_versus_text_and_client_config():
    actual = RefreshError("message with synthetic-secret", {"error": "invalid_grant"})
    wrapped = RuntimeError("synthetic-secret")
    wrapped.__cause__ = actual
    assert classify_failure(wrapped, stage="authenticated_read") == "REAUTH_REQUIRED"
    assert (
        classify_failure(RefreshError("invalid_grant synthetic-secret"), stage="authenticated_read")
        == "OAUTH_REJECTED"
    )
    assert (
        classify_failure(
            RefreshError("failed", {"error": "invalid_client"}), stage="authenticated_read"
        )
        == "OAUTH_CLIENT_CONFIG_INVALID"
    )


def test_network_and_provider_timeout_are_not_relogin():
    provider = WindowsDpapiBackendError("synthetic-secret")
    provider.__cause__ = subprocess.TimeoutExpired("synthetic-secret", 1)
    assert classify_failure(provider, stage="provider") == "PROVIDER_TIMEOUT"
    assert (
        classify_failure(WindowsDpapiBackendError("synthetic-secret"), stage="provider")
        == "PROVIDER_BACKEND_BLOCKED"
    )
    assert classify_failure(TimeoutError("secret"), stage="authenticated_read") == "NETWORK_TIMEOUT"
    assert (
        classify_failure(TransportError("secret"), stage="authenticated_read")
        == "NETWORK_UNAVAILABLE"
    )


def test_api_quota_and_access_are_distinct():
    response = Response({"status": "403"})
    quota = HttpError(response, b'{"error":{"errors":[{"reason":"quotaExceeded"}]}}')
    forbidden = HttpError(response, b'{"error":{"errors":[{"reason":"forbidden"}]}}')
    assert classify_failure(quota, stage="authenticated_read") == "QUOTA_EXCEEDED"
    assert classify_failure(forbidden, stage="authenticated_read") == "API_ACCESS_REJECTED"


@pytest.mark.parametrize(
    "payload,status",
    [
        ({"items": [{"id": CHANNEL}]}, "IDENTITY_VERIFIED"),
        ({"items": [{"id": OTHER}]}, "WRONG_CHANNEL"),
        ({"items": []}, "IDENTITY_UNAVAILABLE"),
        ({"items": [{"id": CHANNEL}, {"id": OTHER}]}, "IDENTITY_UNAVAILABLE"),
        ({"items": [{"id": CHANNEL}], "nextPageToken": "secret"}, "IDENTITY_UNAVAILABLE"),
    ],
)
def test_identity_requires_one_exact_channel(payload, status):
    assert classify_identity(payload, CHANNEL) == status


def test_worker_rejects_incomplete_success_envelope():
    child = "import json; print(json.dumps({'status':'IDENTITY_VERIFIED','provider':'windows-dpapi','credential_set':'1','present':{'YT_REFRESH_TOKEN':True}}))"
    assert run_worker([sys.executable, "-c", child], timeout=10)["status"] == "DIAGNOSTIC_FAILED"


@pytest.mark.parametrize(
    "name", ["ChainerBackend", "PlaintextKeyring", "SimpleKeyring", "EnvironKeyring"]
)
def test_insecure_or_chained_backend_rejected_without_lookup(name):
    assert not keyring_backend_allowed(name)


@pytest.mark.parametrize(
    "status,local_only,expected",
    [
        ("LOCAL_PRESENT_NOT_AUTHENTICATED", False, ("DIAGNOSTIC_FAILED", False)),
        ("IDENTITY_VERIFIED", True, ("DIAGNOSTIC_FAILED", False)),
        ("LOCAL_PRESENT_NOT_AUTHENTICATED", True, ("LOCAL_PRESENT_NOT_AUTHENTICATED", True)),
        ("IDENTITY_VERIFIED", False, ("IDENTITY_VERIFIED", True)),
    ],
)
def test_mode_success_cannot_substitute_local_presence_for_remote_auth(
    status, local_only, expected
):
    assert mode_outcome(status, local_only=local_only) == expected
