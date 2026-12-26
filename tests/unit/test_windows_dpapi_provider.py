"""Unit tests for the Windows CurrentUser DPAPI secret provider."""

from __future__ import annotations

import base64
import json
from subprocess import CompletedProcess
from unittest.mock import patch

import pytest

from src.infrastructure.secrets import get_secret_provider
from src.infrastructure.secrets.keyring_provider import SecretNotFoundError
from src.infrastructure.secrets.windows_dpapi_provider import (
    WindowsDpapiBackendError,
    WindowsDpapiSecretProvider,
)


def _request_from_stdin(mock_run) -> dict[str, str]:
    request_b64 = mock_run.call_args.kwargs["input"]
    return json.loads(base64.b64decode(request_b64).decode("utf-8"))


@pytest.mark.unit
def test_composition_root_selects_windows_dpapi(monkeypatch):
    monkeypatch.setenv("SECRET_PROVIDER", "windows-dpapi")
    with patch("shutil.which", return_value="powershell.exe"):
        provider = get_secret_provider()
    assert isinstance(provider, WindowsDpapiSecretProvider)


@pytest.mark.unit
def test_constructor_fails_closed_without_powershell():
    with (
        patch("shutil.which", return_value=None),
        pytest.raises(WindowsDpapiBackendError, match="no secure fallback"),
    ):
        WindowsDpapiSecretProvider()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_set_transmits_secret_only_via_stdin():
    secret = "token-super-secreto-á"
    completed = CompletedProcess(args=[], returncode=0, stdout="ok", stderr="")
    with patch("subprocess.run", return_value=completed) as mock_run:
        provider = WindowsDpapiSecretProvider(executable="powershell.exe")
        await provider.set("YT_REFRESH_TOKEN", secret)

    argv = mock_run.call_args.args[0]
    assert secret not in " ".join(argv)
    assert secret not in mock_run.call_args.kwargs["input"]
    request = _request_from_stdin(mock_run)
    assert base64.b64decode(request["value_b64"]).decode("utf-8") == secret
    assert mock_run.call_args.kwargs["capture_output"] is True
    assert mock_run.call_args.kwargs["check"] is False


@pytest.mark.unit
@pytest.mark.asyncio
async def test_get_decodes_in_memory_response():
    secret = "refresh-token"
    completed = CompletedProcess(
        args=[],
        returncode=0,
        stdout=base64.b64encode(secret.encode()).decode(),
        stderr="",
    )
    with patch("subprocess.run", return_value=completed):
        provider = WindowsDpapiSecretProvider(executable="powershell.exe")
        assert await provider.get("YT_REFRESH_TOKEN") == secret


@pytest.mark.unit
@pytest.mark.asyncio
async def test_exists_does_not_send_a_value():
    completed = CompletedProcess(args=[], returncode=0, stdout="1", stderr="")
    with patch("subprocess.run", return_value=completed) as mock_run:
        provider = WindowsDpapiSecretProvider(executable="powershell.exe")
        assert await provider.exists("YT_REFRESH_TOKEN") is True

    assert "value_b64" not in _request_from_stdin(mock_run)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_missing_secret_maps_to_domain_error():
    completed = CompletedProcess(args=[], returncode=3, stdout="", stderr="")
    with patch("subprocess.run", return_value=completed), pytest.raises(SecretNotFoundError):
        provider = WindowsDpapiSecretProvider(executable="powershell.exe")
        await provider.get("MISSING")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_backend_failure_does_not_include_stderr_or_secret():
    secret = "must-not-leak"
    completed = CompletedProcess(
        args=[], returncode=2, stdout="", stderr=f"backend accidentally said {secret}"
    )
    with (
        patch("subprocess.run", return_value=completed),
        pytest.raises(WindowsDpapiBackendError) as excinfo,
    ):
        provider = WindowsDpapiSecretProvider(executable="powershell.exe")
        await provider.set("YT_REFRESH_TOKEN", secret)

    assert secret not in str(excinfo.value)
    assert "accidentally" not in str(excinfo.value)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_rejects_path_traversal_before_process_start():
    with patch("subprocess.run") as mock_run, pytest.raises(ValueError):
        provider = WindowsDpapiSecretProvider(executable="powershell.exe")
        await provider.get("../token")
    mock_run.assert_not_called()
