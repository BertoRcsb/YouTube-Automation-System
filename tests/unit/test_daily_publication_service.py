"""Daily publication adapter regressions using a local ledger and fake API client."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, time, timedelta
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from src.application.services.authority.order_ledger import OrderLedger, OrderLedgerError
from src.application.services.daily_publication import DailyPublication
from src.application.services.daily_session_store import DailySessionStore
from src.infrastructure.youtube import remote_write_api

CHANNEL = "UC_daily_test_channel"
SESSION = "daily-publication-test"
LIVE_ID = "AbCdEfGhI01"
REMOTE_VIDEO_ID = "NewVideo001"
SAO_PAULO = ZoneInfo("America/Sao_Paulo")


class FakeYouTubeClient:
    """Small async client fake; every apparent remote operation stays in memory."""

    def __init__(
        self,
        *,
        channel_id: str = CHANNEL,
        active_batches=None,
        completed_broadcasts=None,
        remote_duration: float = 420.0,
        remote_video_channel: str | None = None,
        processing=None,
    ):
        self.channel_id = channel_id
        self.active_batches = list(active_batches or [])
        self.completed_broadcasts = list(completed_broadcasts or [])
        self.remote_duration = remote_duration
        self.remote_video_channel = remote_video_channel or channel_id
        self.processing = list(processing or ["succeeded"])
        self.events: list[tuple] = []
        self.videos: dict[str, dict] = {
            LIVE_ID: {
                "video_id": LIVE_ID,
                "channel_id": channel_id,
                "duration_seconds": 3600,
                "title": "Existing live",
                "description": "Existing description",
                "tags": ["existing"],
                "category_id": "20",
                "default_language": "pt-BR",
                "default_audio_language": "pt-BR",
                "privacy_status": "public",
                "scheduled_publish_at_utc": None,
                "thumbnails": {},
            }
        }

    async def get_authenticated_channel(self):
        self.events.append(("authenticated_channel",))
        return SimpleNamespace(youtube_channel_id=self.channel_id)

    async def list_live_broadcasts(self, *, broadcast_status=None, broadcast_id=None):
        self.events.append(("list_live_broadcasts", broadcast_status, broadcast_id))
        if broadcast_status == "active":
            return self.active_batches.pop(0) if self.active_batches else []
        return [
            row
            for row in self.completed_broadcasts
            if broadcast_id is None or row.get("broadcast_id") == broadcast_id
        ]

    async def upload_video(
        self,
        file_path,
        title,
        description,
        tags,
        category_id="20",
        privacy_status="private",
        default_language=None,
        default_audio_language=None,
    ):
        self.events.append(("upload_video", file_path, privacy_status))
        self.videos[REMOTE_VIDEO_ID] = {
            "video_id": REMOTE_VIDEO_ID,
            "channel_id": self.remote_video_channel,
            "duration_seconds": self.remote_duration,
            "title": title,
            "description": description,
            "tags": list(tags),
            "category_id": str(category_id),
            "default_language": default_language,
            "default_audio_language": default_audio_language,
            "privacy_status": privacy_status,
            "scheduled_publish_at_utc": None,
            "thumbnails": {},
        }
        return REMOTE_VIDEO_ID

    async def get_video_details(self, video_id):
        self.events.append(("get_video_details", video_id))
        if video_id not in self.videos:
            # The live package applies metadata to an already existing broadcast.
            return {
                "video_id": video_id,
                "channel_id": self.channel_id,
                "duration_seconds": 3600,
                "title": "Existing live",
                "description": "Existing description",
                "tags": ["existing"],
                "category_id": "20",
                "default_language": "pt-BR",
                "default_audio_language": "pt-BR",
                "privacy_status": "public",
                "scheduled_publish_at_utc": None,
                "thumbnails": {},
            }
        return dict(self.videos[video_id])

    async def update_video_metadata(
        self,
        video_id,
        *,
        title,
        description,
        tags,
        category_id=None,
        default_language=None,
        default_audio_language=None,
    ):
        self.events.append(("update_video_metadata", video_id))
        self.videos[video_id].update(
            {
                "title": title,
                "description": description,
                "tags": list(tags),
                "category_id": str(category_id),
                "default_language": default_language,
                "default_audio_language": default_audio_language,
            }
        )

    async def set_thumbnail(self, video_id, image_path):
        self.events.append(("set_thumbnail", video_id, image_path))
        self.videos.setdefault(video_id, {})["thumbnails"] = {
            "custom": {"url": "https://i.ytimg.com/vi/fake/hqdefault.jpg"}
        }
        return {"items": [{"url": "https://i.ytimg.com/vi/fake/hqdefault.jpg"}]}

    async def get_video_status(self, video_id):
        self.events.append(("get_video_status", video_id))
        status = self.processing.pop(0) if len(self.processing) > 1 else self.processing[0]
        return {
            "processing_status": status,
            "upload_status": "processed" if status == "succeeded" else "uploaded",
        }

    async def update_video_privacy(self, video_id, privacy_status):
        self.events.append(("update_video_privacy", video_id, privacy_status))
        self.videos[video_id]["privacy_status"] = privacy_status

    async def schedule_video(self, video_id, publish_at_utc):
        self.events.append(("schedule_video", video_id, publish_at_utc))
        self.videos[video_id]["scheduled_publish_at_utc"] = publish_at_utc


class RecordingGateway:
    """Mock gateway that routes intents through the real remote API adapter."""

    instances: list[RecordingGateway] = []
    upload_ids: dict[str, str] = {}

    def __init__(self, api, expected_channel_id, *, order_ledger, processing_poll_limit=1):
        self.api = api
        self.expected_channel_id = expected_channel_id
        self.ledger = order_ledger
        self.intents = []
        self.seeded = []
        self.__class__.instances.append(self)

    def seed_existing_video(self, intent, *, video_id):
        self.seeded.append((intent.operation, video_id))

    def apply(self, intent, *, authorization):
        self.intents.append(intent)
        if intent.operation == "upload_private":
            video_id = self.upload_ids.get(intent.order_id)
            if video_id is None:
                video_id = self.api.insert_private_video(
                    metadata=intent.metadata_payload,
                    source_sha256=intent.source_hashes[0],
                )
                self.upload_ids[intent.order_id] = video_id
            processing = self.api.get_video_status(video_id)
            if processing != "succeeded":
                return SimpleNamespace(
                    remote_video_id=video_id, processing_status=processing, readback_matches=False
                )
            return SimpleNamespace(
                remote_video_id=video_id, processing_status="succeeded", readback_matches=True
            )
        video_id = next((item[1] for item in reversed(self.seeded)), REMOTE_VIDEO_ID)
        if intent.operation == "update_metadata":
            self.api.update_metadata(video_id, metadata=intent.metadata_payload)
        elif intent.operation == "set_thumbnail":
            self.api.stage_thumbnail(video_id, intent.thumbnail_path)
            self.api.set_thumbnail(video_id, thumbnail_sha256=intent.thumbnail_sha256)
        elif intent.operation == "set_privacy":
            self.api.set_privacy(video_id, privacy_status=intent.privacy_status)
        elif intent.operation == "schedule_publish":
            self.api.schedule_publish(video_id, publish_at_utc=intent.scheduled_publish_at_utc)
        remote = self.api.get_video(video_id)
        matches = (
            remote.get("privacy_status") == intent.privacy_status
            if intent.operation == "set_privacy"
            else all(
                remote["metadata"].get(key) == value
                for key, value in intent.metadata_payload.items()
            )
            if intent.operation == "update_metadata"
            else True
        )
        return SimpleNamespace(
            remote_video_id=video_id, processing_status="succeeded", readback_matches=matches
        )


@pytest.fixture(autouse=True)
def clear_gateway_cache():
    RecordingGateway.instances.clear()
    RecordingGateway.upload_ids.clear()


def _today() -> str:
    return datetime.now(SAO_PAULO).date().isoformat()


def _live_start() -> str:
    return datetime.now(SAO_PAULO).isoformat()


def _make_store(tmp_path: Path, *, ended: bool = False, live_id: str | None = None):
    store = DailySessionStore(tmp_path / "live_sessions", CHANNEL)
    now = datetime.now(SAO_PAULO)
    state = {
        "version": 1,
        "session_id": SESSION,
        "channel_id": CHANNEL,
        "date": now.date().isoformat(),
        "created_at": now.isoformat(),
        "context": {"game": "Arma Reforger", "platform": "PS5", "map": "Anizay"},
        "candidates": {},
        "formats": {},
        "sources": [],
        "references": [],
    }
    if ended:
        state["ended_at"] = now.isoformat()
    if live_id:
        state["live_id"] = live_id
    store.save(state)
    return store, state


def _install_service(monkeypatch, store, client):
    monkeypatch.setattr(
        "src.application.services.daily_publication.PublicationGateway", RecordingGateway
    )
    return DailyPublication(
        store=store, ledger=OrderLedger(store.root.parent / "orders"), client_factory=lambda: client
    )


def _write_live_package(tmp_path: Path, state: dict, *, thumbnail: Path | None = None) -> Path:
    metadata = {
        "title": "Arma Reforger PS5 AO VIVO",
        "description": "Live de teste",
        "tags": ["arma reforger"],
        "category_id": "20",
        "default_language": "pt-BR",
        "default_audio_language": "pt-BR",
        "opening_call": "Texto para uso manual",
        "keywords": ["arma reforger"],
    }
    package = {
        "channel_id": CHANNEL,
        "session_id": SESSION,
        "local_date": state["date"],
        "created_at": state["created_at"],
        "kind": "live",
        "metadata": metadata,
        "thumbnail_policy": "custom" if thumbnail else "keep_current",
        "thumbnail_path": str(thumbnail) if thumbnail else None,
        "thumbnail_sha256": hashlib.sha256(thumbnail.read_bytes()).hexdigest()
        if thumbnail
        else None,
        "report": {"status": "READY_FOR_REVIEW"},
    }
    path = tmp_path / "live-package.json"
    path.write_text(json.dumps(package))
    return path


def _write_candidate_package(
    tmp_path: Path,
    state: dict,
    *,
    kind="cuts",
    studio=None,
    thumbnail: Path | None = None,
    final_privacy="public",
):
    video = tmp_path / f"{kind}.mp4"
    video.write_bytes(b"rendered candidate bytes")
    source_hash = "b" * 64
    video_hash = hashlib.sha256(video.read_bytes()).hexdigest()
    package = {
        "channel_id": CHANNEL,
        "session_id": SESSION,
        "local_date": state["date"],
        "live_id": state["live_id"],
        "kind": kind,
        "candidate_id": f"candidate-{kind}",
        "video_path": str(video),
        "video_sha256": video_hash,
        "source_sha256": source_hash,
        "title": "Momento confirmado",
        "description": "Descrição factual",
        "tags": ["gameplay"],
        "category_id": "20",
        "default_language": "pt-BR",
        "default_audio_language": "pt-BR",
        "final_privacy": final_privacy,
        "thumbnail_policy": "custom" if thumbnail else "platform_default",
        "thumbnail_path": str(thumbnail) if thumbnail else None,
        "thumbnail_sha256": hashlib.sha256(thumbnail.read_bytes()).hexdigest()
        if thumbnail
        else None,
        "studio": studio or [],
        "report": {
            "status": "READY_FOR_REVIEW",
            "quality": {
                "passed": True,
                "ffprobe": {
                    "duration_seconds": 42 if kind == "shorts" else 420,
                    "has_audio": True,
                    "width": 1920,
                    "height": 1080,
                },
            },
        },
    }
    if kind == "shorts":
        package["report"]["quality"].update(source_resolution=[3840, 2160], upscaled=False)
        package["report"]["short_editorial_review"] = {
            "status": "VERIFIED",
            **{
                key: package[key]
                for key in ("video_sha256", "source_sha256", "title", "description")
            },
            "opening_evidence": "Reviewed opening",
            "context_evidence": "Reviewed context",
            "payoff_evidence": "Reviewed payoff",
            **dict.fromkeys(
                (
                    "standalone",
                    "factual_title",
                    "native_crop",
                    "mobile_legible",
                    "no_severe_letterbox",
                ),
                True,
            ),
        }
    path = tmp_path / f"{kind}-package.json"
    path.write_text(json.dumps(package))
    return path, package


def _owned_completed_live():
    return {
        "broadcast_id": LIVE_ID,
        "channel_id": CHANNEL,
        "life_cycle_status": "complete",
        "actual_start": _live_start(),
        "actual_end": datetime.now(SAO_PAULO).isoformat(),
    }


def test_berto_studio_gate_never_resolves_configured_factory(tmp_path, monkeypatch):
    from src.application.services.daily_short_capacity import BERTO_EDITORIAL_CHANNEL_ID

    channel_id = BERTO_EDITORIAL_CHANNEL_ID
    store = DailySessionStore(tmp_path / "live_sessions", channel_id)
    publication = DailyPublication(store=store, ledger=OrderLedger(tmp_path / "orders"))
    original = tmp_path / "original.mp4"
    original.write_bytes(b"original live bytes")
    package_path = tmp_path / "package.json"
    package_path.write_text("{}")
    order_id = publication._register(
        state={"session_id": SESSION, "channel_id": channel_id},
        target=LIVE_ID,
        operations={"studio_extras"},
        path=package_path,
        digest=hashlib.sha256(package_path.read_bytes()).hexdigest(),
    )
    auth = publication.ledger.authorization_for(order_id)
    touches = []

    def forbidden_import(module):
        touches.append(module)
        raise RuntimeError("the configured factory must not be imported")

    monkeypatch.setenv("DAILY_STUDIO_ADAPTER", "dangerous_adapter:make")
    monkeypatch.setattr("src.application.services.daily_studio.import_module", forbidden_import)
    operations = [
        {"operation": "card", "required": True},
        {"operation": "trim", "preserve_original": True},
    ]
    result = publication._run_studio(
        operations,
        auth=auth,
        channel_id=channel_id,
        video_id=LIVE_ID,
        ledger_operation="studio_extras",
        target=LIVE_ID,
    )
    assert touches == []
    assert "_studio_adapter" not in publication.__dict__
    assert result[0]["status"] == "PENDING"
    assert "Studio assistido" in result[0]["reason"]
    assert result[0]["target"] == {"channel_id": channel_id, "video_id": LIVE_ID}
    assert result[1]["status"] == "BLOCKED"
    assert original.read_bytes() == b"original live bytes"
    assert operations == [
        {"operation": "card", "required": True},
        {"operation": "trim", "preserve_original": True},
    ]
    with pytest.raises(OrderLedgerError):
        publication._run_studio(
            operations,
            auth=auth,
            channel_id=channel_id,
            video_id=LIVE_ID,
            ledger_operation="set_privacy",
            target=LIVE_ID,
        )
    assert touches == []


def test_studio_resume_uses_only_the_original_package_and_remote_video(tmp_path, monkeypatch):
    store, state = _make_store(tmp_path, ended=True, live_id=LIVE_ID)
    client = FakeYouTubeClient(completed_broadcasts=[_owned_completed_live()])
    publication = _install_service(monkeypatch, store, client)
    monkeypatch.delenv("DAILY_STUDIO_ADAPTER", raising=False)
    package_path, package = _write_candidate_package(
        tmp_path,
        state,
        studio=[
            {
                "operation": "related_video",
                "required": False,
                "payload": {"related_video_id": LIVE_ID},
            }
        ],
    )
    candidate_id = package["candidate_id"]
    original_order = publication.register_candidate(
        channel_id=CHANNEL, session_id=SESSION, live_id=LIVE_ID, package_path=str(package_path)
    )
    state["candidates"][candidate_id] = {"order_id": original_order}
    store.save(state)
    original = publication.publish_candidate(order_id=original_order, session_id=SESSION)
    assert original["status"] == "PUBLISHED"
    assert original["studio"][0]["status"] == "PENDING"

    class Adapter:
        allowed = verified = authenticated_browser_authorized = True
        verification_evidence = "test-fixture"
        allowed_operations = verified_operations = {"related_video"}

        def check_target(self, channel_id, video_id):
            return (channel_id, video_id) == (CHANNEL, REMOTE_VIDEO_ID)

        def verify_related_video_eligibility(self, related_id, channel_id):
            assert (related_id, channel_id) == (LIVE_ID, CHANNEL)
            return {"channel_id": CHANNEL, "privacy": "public"}

        def already_applied(self, operation, channel_id, video_id):
            return True  # An authorized readback can recover a previously applied option.

        def execute(self, _operation, _channel_id, _video_id):
            pytest.fail("a verified existing Studio setting must not be written again")

        def readback(self, _operation, _result, _channel_id, _video_id):
            pytest.fail("readback after mutation should not run")

    resumed = DailyPublication(
        store=store,
        ledger=publication.ledger,
        client_factory=lambda: client,
        studio_surface=Adapter(),
    )
    retry = resumed.register_studio_resume(session_id=SESSION, candidate_id=candidate_id)
    auth = resumed.ledger.authorization_for(retry)
    with pytest.raises(OrderLedgerError, match="does not authorize"):
        resumed.ledger.check(
            auth, channel_id=CHANNEL, operation="set_privacy", target=REMOTE_VIDEO_ID
        )
    intents_before = sum(len(item.intents) for item in RecordingGateway.instances)
    result = resumed.resume_studio(session_id=SESSION, order_id=retry)

    assert result["status"] == "PUBLISHED"
    assert result["video_id"] == REMOTE_VIDEO_ID
    assert result["studio"][0]["status"] == "VERIFIED"
    assert store.load(SESSION)["candidates"][candidate_id]["result"] == result
    assert sum(len(item.intents) for item in RecordingGateway.instances) == intents_before


def test_live_apply_polls_for_today_and_reuses_verified_order(tmp_path, monkeypatch):
    store, state = _make_store(tmp_path)
    yesterday = "2020-01-01T12:00:00-03:00"
    client = FakeYouTubeClient(
        active_batches=[
            [{"broadcast_id": "old-live-001", "actual_start": yesterday}],
            [{"broadcast_id": LIVE_ID, "actual_start": _live_start()}],
        ]
    )
    monkeypatch.setattr(
        "src.application.services.daily_publication.time.sleep", lambda _seconds: None
    )
    service = _install_service(monkeypatch, store, client)
    package = _write_live_package(tmp_path, state)
    order_id = service.register_live(
        channel_id=CHANNEL, session_id=SESSION, package_path=str(package)
    )
    assert (
        service.register_live(channel_id=CHANNEL, session_id=SESSION, package_path=str(package))
        == order_id
    )

    result = service.apply_live(order_id=order_id, session_id=SESSION, wait_seconds=2)
    retry = service.apply_live(order_id=order_id, session_id=SESSION, wait_seconds=0)

    assert result["status"] == "VERIFIED"
    assert retry == result
    assert [e for e in client.events if e[0] == "list_live_broadcasts" and e[1] == "active"] == [
        ("list_live_broadcasts", "active", None)
    ] * 2
    assert [event for event in client.events if event[0] == "update_video_metadata"] == [
        ("update_video_metadata", LIVE_ID)
    ]
    assert store.load(SESSION)["live_id"] == LIVE_ID
    assert service.ledger.load_package(order_id)[0]["finalized_at"] is not None


def test_live_thumbnail_tampering_is_rejected_before_poll_or_write(tmp_path, monkeypatch):
    store, state = _make_store(tmp_path)
    client = FakeYouTubeClient(
        active_batches=[[{"broadcast_id": LIVE_ID, "actual_start": _live_start()}]]
    )
    service = _install_service(monkeypatch, store, client)
    thumb = tmp_path / "thumb.png"
    thumb.write_bytes(b"reviewed thumbnail bytes")
    package = _write_live_package(tmp_path, state, thumbnail=thumb)
    order_id = service.register_live(
        channel_id=CHANNEL, session_id=SESSION, package_path=str(package)
    )
    thumb.write_bytes(b"tampered after review")

    with pytest.raises(ValueError, match="thumbnail.*alterada"):
        service.apply_live(order_id=order_id, session_id=SESSION, wait_seconds=0)

    assert not client.events
    assert RecordingGateway.instances == []


def test_candidate_source_ownership_blocks_upload(tmp_path, monkeypatch):
    store, state = _make_store(tmp_path, ended=True, live_id=LIVE_ID)
    foreign_live = {**_owned_completed_live(), "channel_id": "UC_someone_else"}
    client = FakeYouTubeClient(completed_broadcasts=[foreign_live])
    service = _install_service(monkeypatch, store, client)
    package_path, _ = _write_candidate_package(tmp_path, state)
    order_id = service.register_candidate(
        channel_id=CHANNEL, session_id=SESSION, live_id=LIVE_ID, package_path=str(package_path)
    )

    with pytest.raises(ValueError, match="owned by the authenticated channel"):
        service.publish_candidate(order_id=order_id, session_id=SESSION)

    assert not any(event[0] == "upload_video" for event in client.events)
    assert len(RecordingGateway.instances) == 1
    assert RecordingGateway.instances[0].intents == []


@pytest.mark.parametrize(
    "required",
    [True, False],
    ids=["required-blocks-promotion", "optional-pending-allows-promotion"],
)
def test_required_studio_blocks_promotion_but_optional_pending_does_not(
    tmp_path, monkeypatch, required
):
    store, state = _make_store(tmp_path, ended=True, live_id=LIVE_ID)
    client = FakeYouTubeClient(completed_broadcasts=[_owned_completed_live()])
    service = _install_service(monkeypatch, store, client)
    studio = [
        {
            "operation": "card",
            "required": required,
            "status": "PENDING",
            "target": {"channel_id": None, "video_id": None},
            "payload": {},
        }
    ]
    package_path, package = _write_candidate_package(tmp_path, state, studio=studio)
    order_id = service.register_candidate(
        channel_id=CHANNEL, session_id=SESSION, live_id=LIVE_ID, package_path=str(package_path)
    )

    result = service.publish_candidate(order_id=order_id, session_id=SESSION)
    writes = [intent.operation for intent in RecordingGateway.instances[0].intents]

    if required:
        assert result["status"] == "PENDING_STUDIO"
        assert "set_privacy" not in writes
        assert client.videos[REMOTE_VIDEO_ID]["privacy_status"] == "private"
    else:
        assert result["status"] == "PUBLISHED"
        assert "set_privacy" in writes
        assert result["studio"][0]["status"] == "PENDING"
        assert client.videos[REMOTE_VIDEO_ID]["privacy_status"] == "public"
    assert package["final_privacy"] == "public"


@pytest.mark.parametrize(
    ("remote_channel", "remote_duration"),
    [("UC_foreign", 42), (CHANNEL, 55)],
    ids=["remote-channel-mismatch", "duration-mismatch"],
)
def test_remote_format_and_ownership_readback_precede_promotion(
    tmp_path, monkeypatch, remote_channel, remote_duration
):
    store, state = _make_store(tmp_path, ended=True, live_id=LIVE_ID)
    client = FakeYouTubeClient(
        completed_broadcasts=[_owned_completed_live()],
        remote_video_channel=remote_channel,
        remote_duration=remote_duration,
    )
    service = _install_service(monkeypatch, store, client)
    package_path, _ = _write_candidate_package(tmp_path, state)
    order_id = service.register_candidate(
        channel_id=CHANNEL, session_id=SESSION, live_id=LIVE_ID, package_path=str(package_path)
    )

    result = service.publish_candidate(order_id=order_id, session_id=SESSION)

    assert result["status"] == "PENDING"
    assert result["reason"] == "REMOTE_MEDIA_MISMATCH"
    assert any(
        event[0] == "get_video_details" and event[1] == REMOTE_VIDEO_ID for event in client.events
    )
    assert "set_privacy" not in [
        intent.operation for intent in RecordingGateway.instances[0].intents
    ]
    assert client.videos[REMOTE_VIDEO_ID]["privacy_status"] == "private"


def test_candidate_retry_reuses_order_and_uploaded_video(tmp_path, monkeypatch):
    store, state = _make_store(tmp_path, ended=True, live_id=LIVE_ID)
    client = FakeYouTubeClient(
        completed_broadcasts=[_owned_completed_live()], processing=["processing", "succeeded"]
    )
    service = _install_service(monkeypatch, store, client)
    package_path, _ = _write_candidate_package(tmp_path, state, final_privacy="private")
    order_id = service.register_candidate(
        channel_id=CHANNEL, session_id=SESSION, live_id=LIVE_ID, package_path=str(package_path)
    )
    assert (
        service.register_candidate(
            channel_id=CHANNEL, session_id=SESSION, live_id=LIVE_ID, package_path=str(package_path)
        )
        == order_id
    )

    first = service.publish_candidate(order_id=order_id, session_id=SESSION)
    second = service.publish_candidate(order_id=order_id, session_id=SESSION)

    assert first["status"] == "PENDING"
    assert first["reason"] == "processing"
    assert second["status"] == "VERIFIED"
    assert second["video_id"] == REMOTE_VIDEO_ID
    assert [event for event in client.events if event[0] == "upload_video"] == [
        ("upload_video", str(tmp_path / "cuts.mp4"), "private")
    ]


def test_remote_write_api_rechecks_thumbnail_bytes_before_upload(tmp_path):
    client = FakeYouTubeClient()
    api = remote_write_api.YouTubeRemoteWriteApi(client, CHANNEL, tmp_path / "attestations.json")
    thumb = tmp_path / "thumb.png"
    thumb.write_bytes(b"original image")
    api.stage_thumbnail(REMOTE_VIDEO_ID, str(thumb))
    thumb.write_bytes(b"changed after staging")

    with pytest.raises(ValueError, match="thumbnail file changed"):
        api.set_thumbnail(
            REMOTE_VIDEO_ID, thumbnail_sha256=hashlib.sha256(b"original image").hexdigest()
        )

    assert not any(event[0] == "set_thumbnail" for event in client.events)


def test_started_after_preparation_handles_midnight_and_stale_lives():
    from datetime import timedelta

    from src.application.services.daily_publication import _started_after_preparation

    created = datetime.now(SAO_PAULO).replace(hour=23, minute=40, second=0, microsecond=0)
    state = {"created_at": created.isoformat(), "date": created.date().isoformat()}
    assert _started_after_preparation(created + timedelta(minutes=50), state)  # 00:30 next day
    assert _started_after_preparation(created - timedelta(hours=5, minutes=59), state)
    assert not _started_after_preparation(created - timedelta(hours=6, minutes=1), state)
    legacy = {"created_at": "garbage", "date": created.date().isoformat()}
    assert _started_after_preparation(created, legacy)
    assert not _started_after_preparation(created + timedelta(days=1), legacy)


def _publish_short_with_thumbnail(tmp_path, monkeypatch, *, refuse):
    # Isolate legacy thumbnail gateway behavior from the currently closed
    # editorial gate. This mock is not a production review path.
    monkeypatch.setattr(
        "src.application.services.shorts_editorial_gate.short_review_reasons", lambda _: []
    )
    store, state = _make_store(tmp_path, ended=True, live_id=LIVE_ID)
    client = FakeYouTubeClient(remote_duration=42, completed_broadcasts=[_owned_completed_live()])
    service = _install_service(monkeypatch, store, client)
    cover = tmp_path / "cover.jpg"
    cover.write_bytes(b"short cover bytes")
    package_path, _ = _write_candidate_package(
        tmp_path, state, kind="shorts", thumbnail=cover, final_privacy="public"
    )
    package = json.loads(package_path.read_text())
    package["report"]["quality"]["ffprobe"].update(width=1080, height=1920)
    package_path.write_text(json.dumps(package))
    if refuse:
        original = RecordingGateway.apply

        def refusing(self, intent, *, authorization):
            if intent.operation == "set_thumbnail":
                raise RuntimeError("HTTP 403: custom thumbnails not allowed for this Short")
            return original(self, intent, authorization=authorization)

        monkeypatch.setattr(RecordingGateway, "apply", refusing)
    order_id = service.register_candidate(
        channel_id=CHANNEL, session_id=SESSION, live_id=LIVE_ID, package_path=str(package_path)
    )
    return service.publish_candidate(order_id=order_id, session_id=SESSION)


def test_short_cover_applied_when_api_accepts(tmp_path, monkeypatch):
    """Spec 002 RF-09 / CA-07."""
    result = _publish_short_with_thumbnail(tmp_path, monkeypatch, refuse=False)
    assert result["status"] == "PUBLISHED"
    assert result["short_cover"] == {"applied": True}


def test_short_cover_refusal_never_blocks_the_short(tmp_path, monkeypatch):
    """Spec 002 RF-09 / CA-07: the Short stays published; a Studio task is recorded."""
    result = _publish_short_with_thumbnail(tmp_path, monkeypatch, refuse=True)
    assert result["status"] == "PUBLISHED"
    assert result["short_cover"]["applied"] is False
    assert "403" in result["short_cover"]["error"]
    assert "Studio" in result["short_cover"]["manual_task"]


def test_candidate_upload_carries_the_language_the_package_declares(tmp_path, monkeypatch):
    """Spec 007 RF-04: pt-BR declared in the package goes out with the upload itself."""
    store, state = _make_store(tmp_path, ended=True, live_id=LIVE_ID)
    client = FakeYouTubeClient(completed_broadcasts=[_owned_completed_live()])
    service = _install_service(monkeypatch, store, client)
    package_path, package = _write_candidate_package(tmp_path, state, final_privacy="private")
    assert package["default_language"] == package["default_audio_language"] == "pt-BR"
    order_id = service.register_candidate(
        channel_id=CHANNEL, session_id=SESSION, live_id=LIVE_ID, package_path=str(package_path)
    )

    result = service.publish_candidate(order_id=order_id, session_id=SESSION)

    assert result["status"] == "VERIFIED"
    uploaded = client.videos[REMOTE_VIDEO_ID]
    assert (uploaded["default_language"], uploaded["default_audio_language"]) == ("pt-BR", "pt-BR")
    # Sent with the upload: no metadata patch was needed to fix the language afterwards.
    assert not any(event[0] == "update_video_metadata" for event in client.events)


def test_manual_studio_belongs_to_the_result_and_never_to_the_package_hash(tmp_path, monkeypatch):
    """Spec 007 RF-11: the Studio hints of a Short are outside the authorized package."""
    monkeypatch.setattr(
        "src.application.services.shorts_editorial_gate.short_review_reasons", lambda _: []
    )
    store, state = _make_store(tmp_path, ended=True, live_id=LIVE_ID)
    client = FakeYouTubeClient(remote_duration=42, completed_broadcasts=[_owned_completed_live()])
    service = _install_service(monkeypatch, store, client)
    package_path, _ = _write_candidate_package(tmp_path, state, kind="shorts")
    package = json.loads(package_path.read_text())
    package["report"]["quality"]["ffprobe"].update(width=1080, height=1920)
    package["studio_policy"] = "manual"  # what the daily workflow always sends
    package_path.write_text(json.dumps(package))
    authorized = package_path.read_bytes()
    order_id = service.register_candidate(
        channel_id=CHANNEL, session_id=SESSION, live_id=LIVE_ID, package_path=str(package_path)
    )

    result = service.publish_candidate(order_id=order_id, session_id=SESSION)

    assert result["status"] == "PUBLISHED"
    assert result["manual_studio"] == {
        "edit_url": f"https://studio.youtube.com/video/{REMOTE_VIDEO_ID}/edit",
        "related_video_id": LIVE_ID,
    }
    record, raw = service.ledger.load_package(order_id)
    assert package_path.read_bytes() == authorized
    assert record["payload_sha256"] == hashlib.sha256(authorized).hexdigest()
    assert "manual_studio" not in json.loads(raw)


def _gameplay_package(duration: float, **extra) -> dict:
    return {
        "kind": "gameplay",
        "report": {
            "quality": {
                "passed": True,
                "ffprobe": {"duration_seconds": duration, "has_audio": True},
            }
        },
        **extra,
    }


def test_gameplay_gate_accepts_thirty_minutes_and_refuses_thirty_six() -> None:
    assert DailyPublication._validate_media(_gameplay_package(1800.0)) == 1800.0
    with pytest.raises(ValueError):
        DailyPublication._validate_media(_gameplay_package(2160.0))


def test_gigante_compilation_may_exceed_the_ordinary_gameplay_maximum() -> None:
    gigante = _gameplay_package(
        3600.0, session_id="compilacao-2026-12-05-1", moment_source="gigante"
    )
    assert DailyPublication._validate_media(gigante) == 3600.0
    with pytest.raises(ValueError):
        DailyPublication._validate_media({**gigante, "report": _gameplay_package(4501.0)["report"]})
    # a claimed gigante without a compilation session does not get the longer limit
    with pytest.raises(ValueError):
        DailyPublication._validate_media(
            _gameplay_package(3600.0, session_id="2026-12-05-1", moment_source="gigante")
        )
    with pytest.raises(ValueError):
        DailyPublication._validate_media(
            _gameplay_package(3600.0, session_id="compilacao-2026-12-05-1")
        )


def _publish_candidate_started_at(
    tmp_path, monkeypatch, *, start_offset_days, start_clock, created_at=None
):
    """Publish a candidate whose source live starts on session date + offset at a local clock time."""
    store, state = _make_store(tmp_path, ended=True, live_id=LIVE_ID)
    if created_at is not None:
        state["created_at"] = created_at.isoformat()
        store.save(state)
    session_day = datetime.fromisoformat(state["date"]).date()
    start = datetime.combine(
        session_day + timedelta(days=start_offset_days), start_clock, tzinfo=SAO_PAULO
    )
    live = {
        "broadcast_id": LIVE_ID,
        "channel_id": CHANNEL,
        "life_cycle_status": "complete",
        "actual_start": start.isoformat(),
        "actual_end": (start + timedelta(hours=1)).isoformat(),
    }
    client = FakeYouTubeClient(completed_broadcasts=[live])
    service = _install_service(monkeypatch, store, client)
    package_path, _ = _write_candidate_package(tmp_path, state, final_privacy="private")
    order_id = service.register_candidate(
        channel_id=CHANNEL, session_id=SESSION, live_id=LIVE_ID, package_path=str(package_path)
    )
    return service.publish_candidate(order_id=order_id, session_id=SESSION)


def test_live_started_after_midnight_of_the_next_day_publishes(tmp_path, monkeypatch):
    """Prepared on the session day, on air at 00:25 of the next local day, same live_id."""
    result = _publish_candidate_started_at(
        tmp_path, monkeypatch, start_offset_days=1, start_clock=time(0, 25)
    )
    assert result["status"] == "VERIFIED"


def test_live_two_days_after_the_session_date_is_refused(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="does not match the session local_date"):
        _publish_candidate_started_at(
            tmp_path, monkeypatch, start_offset_days=2, start_clock=time(0, 25)
        )


def test_next_day_live_starting_before_created_at_is_refused(tmp_path, monkeypatch):
    created = datetime.combine(
        datetime.now(SAO_PAULO).date() + timedelta(days=1), time(1, 0), tzinfo=SAO_PAULO
    )
    with pytest.raises(ValueError, match="does not match the session local_date"):
        _publish_candidate_started_at(
            tmp_path,
            monkeypatch,
            start_offset_days=1,
            start_clock=time(0, 25),
            created_at=created,
        )


def test_legacy_short_rejected_at_registration_and_at_upload(tmp_path, monkeypatch):
    """An old READY_FOR_REVIEW flag cannot authorize a new upload."""
    store, state = _make_store(tmp_path, ended=True, live_id=LIVE_ID)
    client = FakeYouTubeClient(remote_duration=42, completed_broadcasts=[_owned_completed_live()])
    service = _install_service(monkeypatch, store, client)
    package_path, package = _write_candidate_package(tmp_path, state, kind="shorts")
    package["report"]["quality"]["ffprobe"].update(width=1080, height=1920)
    package["report"].pop("short_editorial_review")
    package_path.write_text(json.dumps(package))
    register = {
        "channel_id": CHANNEL,
        "session_id": SESSION,
        "live_id": LIVE_ID,
        "package_path": str(package_path),
    }

    with pytest.raises(ValueError, match="REVIEW_REQUIRED"):
        service.register_candidate(**register)

    # Simulate an order that was registered before the new gate existed.
    # The real gate remains active at upload, and the ledger package is immutable.
    with monkeypatch.context() as m:
        m.setattr(type(service), "_validate_media", staticmethod(lambda _package: 42))
        order_id = service.register_candidate(**register)
    with pytest.raises(ValueError, match="REVIEW_REQUIRED"):
        service.publish_candidate(order_id=order_id, session_id=SESSION)
    assert not client.events
    assert RecordingGateway.instances == []
