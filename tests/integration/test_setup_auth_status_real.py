"""Real setup CLI subprocesses with isolated configuration; never authenticate."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize(
    ("provider", "credential_set", "expected"),
    [
        ("", "", "CONFIG_PROVIDER_UNSET"),
        ("not-a-provider", "", "CONFIG_PROVIDER_UNSUPPORTED"),
        ("keyring", "99", "CONFIG_CREDENTIAL_SET_INVALID"),
    ],
)
def test_setup_local_auth_failure_does_not_request_login(
    tmp_path: Path, provider: str, credential_set: str, expected: str
) -> None:
    repo = Path(__file__).resolve().parents[2]
    home = tmp_path / "home"
    home.mkdir()
    config = tmp_path / "config"
    config.mkdir()
    config.joinpath("channel.yaml").write_text(
        'canal:\n  nome: "Synthetic test"\n  id: "UC0000000000000000000000"\n',
        encoding="utf-8",
    )
    tmp_path.joinpath(".env").write_text(
        "# disposable setup fixture, no credentials\n", encoding="utf-8"
    )
    # Whitelist infrastructure vars only. No inherited account/provider secrets.
    env = {
        name: os.environ[name]
        for name in ("PATH", "SystemRoot", "WINDIR", "ComSpec", "PATHEXT", "TEMP", "TMP")
        if name in os.environ
    }
    env.update(
        HOME=str(home),
        USERPROFILE=str(home),
        XDG_CONFIG_HOME=str(home / ".config"),
        LOCALAPPDATA=str(home / "local"),
        APPDATA=str(home / "roaming"),
        PYTHONPATH=str(repo),
        PYTHON_DOTENV_DISABLED="1",
        PYTHON_KEYRING_BACKEND="keyring.backends.null.Keyring",
        YOUTUBE_EXPECTED_CHANNEL_ID="UC0000000000000000000000",
        SECRET_PROVIDER=provider,
        YOUTUBE_CREDENTIAL_SET=credential_set,
    )
    before = tmp_path.joinpath(".env").read_bytes()
    result = subprocess.run(
        [sys.executable, "-m", "src.interfaces.cli.main", "configurar", "--json"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    rows = json.loads(result.stdout)
    auth = next(row for row in rows if row["item"] == "Login do YouTube")
    client = next(row for row in rows if row["item"].startswith("Cliente OAuth"))
    channel = next(row for row in rows if row["item"].startswith("Canal detectado"))
    assert auth["status"] == expected
    assert auth["ok"] is False and auth["required"] is True
    assert auth["authenticated"] is False
    assert "configurar login" not in auth["next"]
    assert client["required"] is False
    assert channel["ok"] is True
    assert "configurar login" not in channel["next"]
    assert tmp_path.joinpath(".env").read_bytes() == before
    assert not home.joinpath(".config", "youtube-automation", "client_secret.json").exists()
