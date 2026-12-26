"""Real local regression: internal research must never become public metadata."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.integration


def test_max_seo_keeps_internal_research_out_of_public_metadata(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / "config"),
        "XDG_DATA_HOME": str(home / "data"),
        "STORAGE_PATH": str(tmp_path / "storage"),
        "PYTHONPATH": str(ROOT),
        "PYTHONUTF8": "1",
        "PYTHON_DOTENV_DISABLED": "1",
        "SECRET_PROVIDER": "disabled",
        "PYTHON_KEYRING_BACKEND": "keyring.backends.null.Keyring",
    }
    if "SYSTEMROOT" in os.environ:
        env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]

    # This subprocess uses the actual filesystem store and optimizer and
    # imports no root conftest. The declared subject is laboratory metadata,
    # not a claim about imagery, a transcript or an external service.
    check = """
import asyncio

from src.interfaces.cli.pipeline_commands import PipelineRunStore, _generate_seo

store = PipelineRunStore("seo-research-contract")
store.state["optimization_level"] = "MAX"
store.put("content_identity", {"subject": "Geometria de teste", "content_type": "vídeo"})
store.put("research", {
    "youtube_search": {"status": "UNAVAILABLE"},
    "channel_history": {"status": "UNAVAILABLE"},
    "vidiq": {"status": "SKIPPED"},
})
result = asyncio.run(_generate_seo(store, "Registro local de geometria", "GENERAL"))
assert result["description"].startswith("Vídeo sobre Geometria de teste."), result
public = (result["selected_title"] + "\\n" + result["description"]).casefold()
for diagnostic in ("evidence sources", "youtube_search", "channel_history",
                   "vidiq_optional", "comparable titles", "channel history titles",
                   "key moments"):
    assert diagnostic not in public, result
assert "YOUTUBE_SEARCH_UNAVAILABLE" in result["evidence_sources"], result
assert "CHANNEL_HISTORY_UNAVAILABLE" in result["evidence_sources"], result
assert "VIDIQ_SKIPPED" in result["evidence_sources"], result
"""
    completed = subprocess.run(
        [sys.executable, "-c", check],
        cwd=tmp_path,
        env=env,
        text=True,
        capture_output=True,
        timeout=120,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
