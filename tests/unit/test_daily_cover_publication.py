import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from src.application.services.authority.order_ledger import OrderLedger
from src.application.services.daily_optimize import synthetic_state
from src.application.services.daily_publication import DailyPublication
from src.application.services.daily_session_store import DailySessionStore
from tests.unit.test_daily_publication_service import (
    CHANNEL,
    LIVE_ID,
    FakeYouTubeClient,
    RecordingGateway,
    _today,
)

GATEWAY = "src.application.services.daily_publication.PublicationGateway"
METADATA_OR_VISIBILITY = {"update_video_metadata", "update_video_privacy", "schedule_video"}


@pytest.fixture(autouse=True)
def _clear():
    RecordingGateway.instances.clear()


@pytest.fixture
def client():
    return FakeYouTubeClient()


@pytest.fixture
def build_service(tmp_path, monkeypatch, client):
    def build(gateway=RecordingGateway):
        monkeypatch.setattr(GATEWAY, gateway)
        service = DailyPublication(
            store=DailySessionStore(tmp_path / "live_sessions", CHANNEL),
            ledger=OrderLedger(tmp_path / "orders"),
            client_factory=lambda: client,
        )
        service.cover_retry_seconds = 0
        return service

    return build


def _jpeg(path: Path, color=(200, 30, 30)) -> Path:
    Image.new("RGB", (64, 36), color).save(path, "JPEG")
    return path


def _cover_package(tmp_path, *, kind="cover", video_id=LIVE_ID):
    tmp_path.mkdir(parents=True, exist_ok=True)
    cover = _jpeg(tmp_path / "cover.jpg")
    package = {
        "kind": kind,
        "existing_video_id": video_id,
        "channel_id": CHANNEL,
        "session_id": f"cover-{LIVE_ID}",
        "run_id": f"cover-{LIVE_ID}",
        "local_date": _today(),
        "thumbnail_path": str(cover),
        "thumbnail_sha256": hashlib.sha256(cover.read_bytes()).hexdigest(),
        "report": {"status": "READY_FOR_REVIEW"},
    }
    path = tmp_path / "work" / "cover-package.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(package), encoding="utf-8")
    return path, package, cover


def _intents():
    return [intent for gateway in RecordingGateway.instances for intent in gateway.intents]


def _order_files(tmp_path):
    return sorted((tmp_path / "orders").glob("*.json"))


def test_register_and_apply_replaces_only_the_cover(tmp_path, client, build_service):
    path, package, _ = _cover_package(tmp_path)
    service = build_service()
    state = synthetic_state(package)

    order_id = service.register_cover(state=state, package_path=str(path))
    assert isinstance(order_id, str) and order_id
    out = service.apply_cover(order_id=order_id, state=state, video_id=LIVE_ID)

    assert out["status"] == "VERIFIED" and out["video_id"] == LIVE_ID
    assert out["thumbnail"]["applied"] is True
    intents = _intents()
    assert len(intents) == 1 and intents[0].operation == "set_thumbnail"
    assert any(e[0] == "set_thumbnail" for e in client.events)
    assert not any(e[0] in METADATA_OR_VISIBILITY for e in client.events)
    assert client.videos[LIVE_ID]["title"] == "Existing live"
    assert client.videos[LIVE_ID]["privacy_status"] == "public"


def test_second_apply_is_idempotent_and_writes_nothing(tmp_path, build_service):
    path, package, _ = _cover_package(tmp_path)
    service = build_service()
    state = synthetic_state(package)
    order_id = service.register_cover(state=state, package_path=str(path))

    first = service.apply_cover(order_id=order_id, state=state, video_id=LIVE_ID)
    again = service.apply_cover(order_id=order_id, state=state, video_id=LIVE_ID)

    assert first["status"] == "VERIFIED"
    assert again["idempotent"] is True and again["status"] == "VERIFIED"
    assert len(_intents()) == 1


def test_register_refuses_wrong_kind_bad_id_and_changed_image(tmp_path, build_service):
    service = build_service()

    path, package, _ = _cover_package(tmp_path, kind="shorts")
    with pytest.raises(ValueError, match="kind"):
        service.register_cover(state=synthetic_state(package), package_path=str(path))

    path, package, _ = _cover_package(tmp_path, video_id="bad id!")
    with pytest.raises(ValueError, match="existing_video_id"):
        service.register_cover(state=synthetic_state(package), package_path=str(path))

    path, package, cover = _cover_package(tmp_path)
    cover.write_bytes(b"changed after review")
    with pytest.raises(ValueError, match="thumbnail changed"):
        service.register_cover(state=synthetic_state(package), package_path=str(path))

    assert _order_files(tmp_path) == []


def test_apply_refuses_other_video_and_changed_image(tmp_path, build_service):
    service = build_service()

    path, package, _ = _cover_package(tmp_path)
    state = synthetic_state(package)
    order_id = service.register_cover(state=state, package_path=str(path))
    with pytest.raises(ValueError, match="does not match"):
        service.apply_cover(order_id=order_id, state=state, video_id="OtherVideo1")
    assert _intents() == []

    path, package, cover = _cover_package(tmp_path / "second")
    state = synthetic_state(package)
    order_id = service.register_cover(state=state, package_path=str(path))
    cover.write_bytes(b"swapped between register and apply")
    with pytest.raises(ValueError, match="thumbnail changed"):
        service.apply_cover(order_id=order_id, state=state, video_id=LIVE_ID)
    assert _intents() == []


def test_cover_order_carries_only_the_thumbnail_operation(tmp_path, build_service):
    path, package, _ = _cover_package(tmp_path)
    service = build_service()
    service.register_cover(state=synthetic_state(package), package_path=str(path))

    orders = _order_files(tmp_path)
    assert len(orders) == 1
    record = json.loads(orders[0].read_text(encoding="utf-8"))
    assert record["operations"] == ["thumbnail"]


def test_readback_mismatch_twice_stays_pending_and_not_finalized(tmp_path, build_service):
    class MismatchGateway(RecordingGateway):
        def apply(self, intent, *, authorization):
            self.intents.append(intent)
            return SimpleNamespace(
                remote_video_id=LIVE_ID, processing_status="succeeded", readback_matches=False
            )

    path, package, _ = _cover_package(tmp_path)
    service = build_service(MismatchGateway)
    state = synthetic_state(package)
    order_id = service.register_cover(state=state, package_path=str(path))

    out = service.apply_cover(order_id=order_id, state=state, video_id=LIVE_ID)

    assert out == {"status": "PENDING", "video_id": LIVE_ID, "reason": "REMOTE_THUMBNAIL_MISMATCH"}
    assert len(_intents()) == 2
    record, _ = service.ledger.load_package(order_id)
    assert record.get("finalized_at") is None
    again = service.apply_cover(order_id=order_id, state=state, video_id=LIVE_ID)
    assert "idempotent" not in again


def test_readback_mismatch_then_match_is_verified_on_second_attempt(tmp_path, build_service):
    outcomes = [False, True]

    class FlakyGateway(RecordingGateway):
        def apply(self, intent, *, authorization):
            self.intents.append(intent)
            return SimpleNamespace(
                remote_video_id=LIVE_ID,
                processing_status="succeeded",
                readback_matches=outcomes.pop(0),
            )

    path, package, _ = _cover_package(tmp_path)
    service = build_service(FlakyGateway)
    state = synthetic_state(package)
    order_id = service.register_cover(state=state, package_path=str(path))

    out = service.apply_cover(order_id=order_id, state=state, video_id=LIVE_ID)

    assert out["status"] == "VERIFIED" and out["thumbnail"]["applied"] is True
    assert len(_intents()) == 2
    record, _ = service.ledger.load_package(order_id)
    assert record.get("finalized_at")


def test_gateway_exception_is_pending_with_reason_and_not_finalized(tmp_path, build_service):
    class QuotaGateway(RecordingGateway):
        def apply(self, intent, *, authorization):
            self.intents.append(intent)
            raise RuntimeError("quota")

    path, package, _ = _cover_package(tmp_path)
    service = build_service(QuotaGateway)
    state = synthetic_state(package)
    order_id = service.register_cover(state=state, package_path=str(path))

    out = service.apply_cover(order_id=order_id, state=state, video_id=LIVE_ID)

    assert out["status"] == "PENDING" and out["video_id"] == LIVE_ID
    assert "RuntimeError" in out["reason"]
    record, _ = service.ledger.load_package(order_id)
    assert record.get("finalized_at") is None


def test_visibility_change_during_cover_apply_raises(tmp_path, client, build_service):
    class PrivacyFlipGateway(RecordingGateway):
        def apply(self, intent, *, authorization):
            client.videos[LIVE_ID]["privacy_status"] = "private"
            return super().apply(intent, authorization=authorization)

    path, package, _ = _cover_package(tmp_path)
    service = build_service(PrivacyFlipGateway)
    state = synthetic_state(package)
    order_id = service.register_cover(state=state, package_path=str(path))

    with pytest.raises(ValueError, match="visibility"):
        service.apply_cover(order_id=order_id, state=state, video_id=LIVE_ID)
    record, _ = service.ledger.load_package(order_id)
    assert record.get("finalized_at") is None
