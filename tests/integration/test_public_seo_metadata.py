"""Real local regression: internal research must never become public metadata."""

from __future__ import annotations

import json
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


def test_live_prepare_cli_preserves_owner_audience_seo_offline(tmp_path: Path):
    """Actual CLI package with absent credentials: no external calls or provider doubles."""
    from PIL import Image

    from src.application.services.shorts_metadata_generator import tag_list_cost

    home = tmp_path / "home"
    home.mkdir()
    storage = tmp_path / "storage"
    image = tmp_path / "review-fixture.jpg"
    Image.new("RGB", (1280, 720), "navy").save(image)
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(home),
        "USERPROFILE": str(home),
        "XDG_CONFIG_HOME": str(home / "config"),
        "XDG_DATA_HOME": str(home / "data"),
        "STORAGE_PATH": str(storage),
        "PYTHONPATH": str(ROOT),
        "PYTHONUTF8": "1",
        "PYTHON_DOTENV_DISABLED": "1",
        "SECRET_PROVIDER": "disabled",
        "PYTHON_KEYRING_BACKEND": "keyring.backends.null.Keyring",
        "CHANNEL_PROFILE": str(ROOT / "config/channels/berto-rcsb-plays.yaml"),
        "YOUTUBE_EXPECTED_CHANNEL_ID": "UC6nfEaEIdeBvJzt_jTfE0Dw",
        "DAILY_ART_AI": "0",
    }
    if "SYSTEMROOT" in os.environ:
        env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "src.interfaces.cli.main",
            "daily",
            "preparar a live sobre Arma Reforger",
            "--session-id",
            "seo-audience-local",
            "--platform",
            "PS5",
            "--map",
            "Everon",
            "--mode",
            "PvE",
            "--server",
            "[BR] J4CKASS MISSIONS [PVE][CROSSPLAY]",
            "--cenario",
            "Campanha cooperativa no mapa Everon",
            "--thumbnail",
            str(image),
            "--confirm-art",
        ],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        timeout=180,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    from src.application.services.daily_session_store import DailySessionStore

    state = DailySessionStore(storage / "live_sessions", env["YOUTUBE_EXPECTED_CHANNEL_ID"]).load(
        "seo-audience-local"
    )
    package = json.loads(Path(state["live_package"]).read_text(encoding="utf-8"))
    metadata = package["metadata"]
    tags = metadata["tags"]
    assert 490 <= tag_list_cost(tags) <= 500
    assert len(tags) >= 30 and tags == [tag.lower() for tag in tags]
    assert len(metadata["hashtags"]) <= 15
    assert not {"#arma3", "#arma4", "#squad"}.intersection(metadata["hashtags"])

    for tag in (
        "squad",
        "hell let loose",
        "ready or not",
        "escape from tarkov",
        "gray zone warfare",
        "arma reforger pvp",
        "games",
        "gaming",
        "geek",
    ):
        assert tag in tags
    description = metadata["description"]
    assert "referências de público, não os jogos desta transmissão" in description
    assert "Modo confirmado: PvE" in description
    assert "https://j4ckass.pages.dev/" in description
    assert "https://www.instagram.com/gameplay_do_berto" in description
    assert len(metadata["title"].encode()) <= 100
    assert 4000 <= len(description.encode()) <= 5000
    assert package["research"]["complete"] is False
    assert "https://discord.gg/MaEzQTxwMm" in description
    assert package["report"]["preparation_status"] == "INCOMPLETA"
    assert package["report"]["thumbnail_verified"] is True
    assert '"thumbnail_verified": true' in result.stdout
    assert '"preparation_status": "INCOMPLETA"' in result.stdout
