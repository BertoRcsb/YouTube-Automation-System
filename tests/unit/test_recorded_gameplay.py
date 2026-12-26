import hashlib
import json
from dataclasses import replace
from types import SimpleNamespace

import pytest
from click.testing import CliRunner

from src.application.services import recorded_gameplay as rg
from src.application.services.channel_profile import ChannelProfile
from src.interfaces.cli import recorded_gameplay_commands as cli


@pytest.fixture
def case(tmp_path, monkeypatch):
    source = tmp_path / "capture.mp4"
    source.write_bytes(b"local test fixture only")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    profile = ChannelProfile(name="Berto", community="J4CKASS", platform="PS5", channel_id="own")
    media = SimpleNamespace(
        width=1920, height=1080, fps=60.0, duration_seconds=120.0, has_audio=True
    )
    monkeypatch.setattr(rg.FFProbeWrapper, "probe_video", lambda _: media)
    monkeypatch.setattr(rg, "_verify_full_decode", lambda _: None)
    receipt = {
        "schema": 1,
        "channel_id": "own",
        "video_id": None,
        "content_kind": "recorded_gameplay",
        "owner_authorized_source": True,
        "reviewed_visual_audio": True,
        "reviewed_by": "reviewer",
        "native_no_upscale": True,
        "provenance": "original_capture",
        "native_format": {"width": 1920, "height": 1080, "fps": 60},
        "source_sha256": digest,
        "game": "Arma Reforger",
        "hook": "Corrida em Everon",
        "search_terms": ["Everon", "Arma Reforger Everon", "PvP", "veron"],
        "observations": [
            {"start": 20, "end": 25, "description": "Corrida em Everon perto da ponte"},
            {"start": 80, "end": 85, "description": "Chegada ao ponto de encontro"},
        ],
    }
    return source, receipt, profile, media


def run(case, tmp_path, video_id=None):
    source, receipt, profile, _ = case
    return rg.prepare_recorded_gameplay(
        source=source,
        receipt=receipt,
        profile=profile,
        channel_id="own",
        output_root=tmp_path / "packages",
        video_id=video_id,
    )


def test_recorded_package_is_specific_and_local(case, tmp_path):
    result = run(case, tmp_path)
    p = result["package"]
    assert p["status"] == "READY_FOR_REVIEW"
    assert p["kind"] == "recorded_gameplay" and p["remote_writes"] == 0
    assert p["publication_authorized"] is False and "existing_video_id" not in p
    assert "Corrida em Everon" in p["title"] and "Chegada" in p["description"]
    assert (
        "Corrida em Everon" in p["thumbnail_prompt"] and "Sem selo AO VIVO" in p["thumbnail_prompt"]
    )
    assert p["chapters"]["count"] == 3
    assert p["source"]["sha256"] == case[1]["source_sha256"]
    assert p["source"]["native_format"] == {"width": 1920, "height": 1080, "fps": 60}
    assert p["source"]["provenance_evidence"] == "owner_attestation"
    assert p["source"]["native_format_evidence"] == "owner_attestation"
    assert p["source"]["native_no_upscale_attested"] is True
    assert p["source"]["native_no_upscale_technically_verified"] is False
    assert p["source"]["measured_format"] == {"width": 1920, "height": 1080, "fps": 60}
    assert p["source"]["full_decode_verified"] is True
    assert all(t == t.lower() for t in p["tags"])
    assert "everon" in p["tags"] and "arma reforger everon" in p["tags"]
    assert "pvp" not in p["tags"] and "veron" not in p["tags"]
    assert run(case, tmp_path)["package_path"] == result["package_path"]


@pytest.mark.parametrize("profile_id", ["", "other", None])
def test_rejects_missing_or_different_profile_channel(case, tmp_path, profile_id):
    source, receipt, profile, media = case
    case = source, receipt, replace(profile, channel_id=profile_id), media
    with pytest.raises(rg.RecordedGameplayError, match="Canal autorizado"):
        run(case, tmp_path)
    assert not (tmp_path / "packages").exists()


def test_measured_format_does_not_replace_attested_native_format(case, tmp_path):
    case[1]["native_format"]["fps"] = 59.995
    p = run(case, tmp_path)["package"]["source"]
    assert p["native_format"]["fps"] == 59.995
    assert p["measured_format"]["fps"] == 60.0
    assert p["native_no_upscale_technically_verified"] is False


@pytest.mark.parametrize(
    "field,value",
    [
        ("source_sha256", "different"),
        ("channel_id", "other"),
        ("native_no_upscale", False),
        ("owner_authorized_source", False),
        ("reviewed_visual_audio", False),
        ("provenance", "proxy"),
        ("content_kind", "live"),
        ("native_format", {"width": 1280, "height": 720, "fps": 60}),
        ("observations", []),
        ("hook", "Fato nunca observado"),
        ("video_id", "abcdefghijk"),
    ],
)
def test_rejects_unbound_or_insufficient_evidence(case, tmp_path, field, value):
    case[1][field] = value
    with pytest.raises(rg.RecordedGameplayError):
        run(case, tmp_path)
    assert not list((tmp_path / "packages").rglob("package.json"))


@pytest.mark.parametrize(
    "field,value", [("width", 1280), ("height", 720), ("has_audio", False), ("fps", 0)]
)
def test_rejects_bad_media(case, tmp_path, field, value):
    setattr(case[3], field, value)
    with pytest.raises(rg.RecordedGameplayError):
        run(case, tmp_path)


def test_rejects_incomplete_source(case, tmp_path, monkeypatch):
    def fail(_):
        raise RuntimeError("cannot decode")

    monkeypatch.setattr(rg, "_verify_full_decode", fail)
    with pytest.raises(rg.RecordedGameplayError, match="decodificacao"):
        run(case, tmp_path)


def test_receipt_for_specific_existing_id(case, tmp_path):
    case[1]["video_id"] = "abcdefghijk"
    case[1]["provenance"] = "official_export"
    with pytest.raises(rg.RecordedGameplayError):
        run(case, tmp_path, "zyxwvutsrqp")
    p = run(case, tmp_path, "abcdefghijk")["package"]
    assert p["video_id"] == "abcdefghijk"
    assert p["source"]["remote_ownership_verified"] is False
    assert not p["publication_authorized"]


def test_cli_registered_and_prepares_local(case, tmp_path, monkeypatch):
    from src.interfaces.cli.main import cli as root_cli

    source, receipt, profile, _ = case
    evidence = tmp_path / "evidence.json"
    evidence.write_text(json.dumps(receipt))
    monkeypatch.setattr(cli, "expected_channel_id", lambda: "own")
    monkeypatch.setattr(cli, "load_channel_profile", lambda: profile)
    runner = CliRunner()
    result = runner.invoke(
        root_cli,
        [
            "preparar-gameplay-gravada",
            str(source),
            "--evidence",
            str(evidence),
            "--output-root",
            str(tmp_path / "output"),
        ],
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["status"] == "READY_FOR_REVIEW"
    result = runner.invoke(
        root_cli, ["preparar-gameplay-gravada", "abcdefghijk", "--evidence", str(evidence)]
    )
    assert result.exit_code != 0 and "BLOCKED" in result.output


def test_full_decode_checks_both_streams_without_sampling(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(rg, "media_binary", lambda name: name)
    monkeypatch.setattr(rg.subprocess, "run", lambda *args, **kwargs: calls.append((args, kwargs)))
    rg._verify_full_decode(tmp_path / "capture.mp4")
    args, kwargs = calls[0]
    command = args[0]
    assert command[0] == "ffmpeg"
    assert "-xerror" in command and "explode" in command
    assert "0:v:0" in command and "0:a:0" in command
    assert "-ss" not in command and "-t" not in command and "-frames:v" not in command
    assert command[-3:] == ["-f", "null", "-"] and kwargs["check"] is True
