import json

import pytest

from src.application.services.authority.order_ledger import OrderLedger
from src.application.services.daily_optimize import (
    OptimizeError,
    format_for,
    prepare_optimization,
    synthetic_state,
    validate_metadata,
)
from src.application.services.daily_publication import DailyPublication
from src.application.services.daily_session_store import DailySessionStore
from tests.unit.test_daily_publication_service import (
    CHANNEL,
    LIVE_ID,
    FakeYouTubeClient,
    RecordingGateway,
)

ANALYSIS = {
    "ai_analysis": {"key_moments": [{"description": "Travessia de ponte sob fogo"}]},
    "transcript_segments": [{"text": "Vamos pela ponte agora"}],
    "semantic_events": [],
}
RESEARCH = {"keywords": [{"keyword": "ponte"}]}


@pytest.fixture(autouse=True)
def _clear():
    RecordingGateway.instances.clear()


def _prep(tmp_path, client, **kw):
    media = tmp_path / "video.mp4"
    media.write_bytes(b"fake media")
    args = dict(
        channel_id=CHANNEL, client=client, workdir=tmp_path / "work", game="Arma Reforger",
        source=media, fetch_source=None, analyze=lambda *_: ANALYSIS, research=lambda _c: RESEARCH,
    )
    args.update(kw)
    return prepare_optimization(LIVE_ID, **args)


def test_format_by_duration():
    assert format_for({"duration_seconds": 60}) == "shorts"
    assert format_for({"duration_seconds": 600}) == "cuts"
    assert format_for({"duration_seconds": 3600}) == "gameplay"


def test_validate_rejects_generic_and_oversized():
    with pytest.raises(OptimizeError, match="genérico"):
        validate_metadata("Short: atividade registrada (00:10)", "d", ["a"])
    with pytest.raises(OptimizeError, match="100"):
        validate_metadata("x" * 101, "d", ["a"])
    with pytest.raises(OptimizeError, match="5.000"):
        validate_metadata("t", "é" * 3000, ["a"])


def test_wrong_channel_and_missing_media_and_missing_evidence_block(tmp_path):
    with pytest.raises(OptimizeError, match="não pertence"):
        prepare_optimization(
            LIVE_ID, channel_id="UC_other", client=FakeYouTubeClient(), workdir=tmp_path / "w", game=None,
            source=None, fetch_source=None, analyze=lambda *_: ANALYSIS, research=lambda _c: RESEARCH)
    with pytest.raises(OptimizeError, match="Sem mídia"):
        _prep(tmp_path, FakeYouTubeClient(), source=None)
    with pytest.raises(OptimizeError, match="evidência"):
        _prep(tmp_path, FakeYouTubeClient(), analyze=lambda *_: {"ai_analysis": {"key_moments": []}})


def test_prepare_apply_is_idempotent_and_keeps_visibility(tmp_path, monkeypatch):
    client = FakeYouTubeClient()
    result = _prep(tmp_path, client)
    package = result["package"]
    assert package["report"]["status"] == "READY_FOR_REVIEW"
    assert package["report"]["before"]["title"] == "Existing live"
    assert package["report"]["privacy_before"] == "public"

    monkeypatch.setattr(
        "src.application.services.daily_publication.PublicationGateway", RecordingGateway
    )
    store = DailySessionStore(tmp_path / "live_sessions", CHANNEL)
    service = DailyPublication(
        store=store, ledger=OrderLedger(tmp_path / "orders"), client_factory=lambda: client
    )
    state = synthetic_state(package)
    order_id = service.register_optimization(state=state, package_path=result["package_path"])
    first = service.apply_optimization(order_id=order_id, state=state, video_id=LIVE_ID)
    again = service.apply_optimization(order_id=order_id, state=state, video_id=LIVE_ID)

    assert first["status"] == "VERIFIED" and first["privacy_status"] == "public"
    assert again["idempotent"] is True
    assert client.videos[LIVE_ID]["title"] == package["title"]
    assert [e for e in client.events if e[0] == "update_video_metadata"] and len(
        [e for e in client.events if e[0] == "update_video_metadata"]) == 1
    assert not any(e[0] in {"update_video_privacy", "schedule_video"} for e in client.events)
    assert json.loads(open(result["package_path"]).read())["existing_video_id"] == LIVE_ID


def test_order_for_another_video_is_rejected(tmp_path, monkeypatch):
    client = FakeYouTubeClient()
    result = _prep(tmp_path, client)
    monkeypatch.setattr(
        "src.application.services.daily_publication.PublicationGateway", RecordingGateway
    )
    service = DailyPublication(
        store=DailySessionStore(tmp_path / "live_sessions", CHANNEL),
        ledger=OrderLedger(tmp_path / "orders"), client_factory=lambda: client,
    )
    state = synthetic_state(result["package"])
    order_id = service.register_optimization(state=state, package_path=result["package_path"])
    with pytest.raises(ValueError, match="does not match"):
        service.apply_optimization(order_id=order_id, state=state, video_id="OtherVideo1")


def test_cli_order_prepares_and_applies_end_to_end(tmp_path, monkeypatch):
    import json as _json

    from click.testing import CliRunner

    from src.application.services import daily_media
    from src.interfaces.cli import daily_commands

    client = FakeYouTubeClient()
    media = tmp_path / "video.mp4"
    media.write_bytes(b"fake media")

    async def read_client():
        return client

    monkeypatch.setenv("STORAGE_PATH", str(tmp_path / "storage"))
    monkeypatch.setenv("YOUTUBE_EXPECTED_CHANNEL_ID", CHANNEL)
    monkeypatch.setattr(daily_commands, "_read_client", read_client)
    monkeypatch.setattr(daily_media, "_analysis", lambda *_: ANALYSIS)
    monkeypatch.setattr(
        "src.application.services.daily_publication.PublicationGateway", RecordingGateway
    )
    monkeypatch.setattr(
        daily_commands, "_publication",
        lambda cls, store: cls(store=store, ledger=OrderLedger(tmp_path / "orders"), client_factory=lambda: client),
    )
    out = CliRunner().invoke(
        daily_commands.daily,
        [f"otimizar o vídeo https://youtu.be/{LIVE_ID}", "--game", "Arma Reforger", "--source", str(media)],
    )
    assert out.exit_code == 0, out.output
    payload = _json.loads(out.output[out.output.index("{"):])
    assert payload["status"] == "VERIFIED" and payload["video_id"] == LIVE_ID
    assert payload["before"]["title"] == "Existing live" and payload["after"]["title"] != "Existing live"


def _optimize_with_cover(tmp_path, monkeypatch, *, refuse):
    import hashlib

    client = FakeYouTubeClient()
    result = _prep(tmp_path, client)
    cover = tmp_path / "cover.jpg"
    cover.write_bytes(b"new cover")
    package = {**result["package"], "thumbnail_path": str(cover),
               "thumbnail_sha256": hashlib.sha256(cover.read_bytes()).hexdigest()}
    path = tmp_path / "work" / "package-with-cover.json"
    path.write_text(json.dumps(package))
    monkeypatch.setattr(
        "src.application.services.daily_publication.PublicationGateway", RecordingGateway
    )
    if refuse:
        original = RecordingGateway.apply

        def refusing(self, intent, *, authorization):
            if intent.operation == "set_thumbnail":
                raise RuntimeError("HTTP 403 forbidden")
            return original(self, intent, authorization=authorization)

        monkeypatch.setattr(RecordingGateway, "apply", refusing)
    service = DailyPublication(
        store=DailySessionStore(tmp_path / "live_sessions", CHANNEL),
        ledger=OrderLedger(tmp_path / "orders"), client_factory=lambda: client,
    )
    state = synthetic_state(package)
    order_id = service.register_optimization(state=state, package_path=str(path))
    return client, service.apply_optimization(order_id=order_id, state=state, video_id=LIVE_ID)


def test_optimization_replaces_the_cover_with_readback(tmp_path, monkeypatch):
    """Spec 002 RF-13 / D-05 (CA-11): metadata and new cover, visibility untouched."""
    client, out = _optimize_with_cover(tmp_path, monkeypatch, refuse=False)
    assert out["status"] == "VERIFIED" and out["thumbnail"]["applied"] is True
    assert any(e[0] == "set_thumbnail" for e in client.events)
    assert not any(e[0] in {"update_video_privacy", "schedule_video"} for e in client.events)


def test_cover_refusal_keeps_verified_metadata_and_reports(tmp_path, monkeypatch):
    client, out = _optimize_with_cover(tmp_path, monkeypatch, refuse=True)
    assert out["status"] == "VERIFIED"
    assert out["thumbnail"]["applied"] is False and "403" in out["thumbnail"]["error"]
