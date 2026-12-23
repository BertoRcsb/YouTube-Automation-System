import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from click.testing import CliRunner

from src.application.services import social_inventory, social_publication
from src.application.services.learning.ledger_store import load_ledger
from src.application.services.shorts_visual_evidence import sha256_file
from src.interfaces.cli import social_commands
from src.interfaces.cli.daily_commands import daily

NOW = datetime(2026, 11, 24, 12, tzinfo=UTC)
VIDEO = "3j-iqzagkxg"
ACCOUNTS = {
    network: {"id": network, "handle": f"berto_{network}"}
    for network in social_publication.NETWORKS
}


class FakePublisher:
    def __init__(self):
        self.remote = {}
        self.publish_calls = []
        self.published = False

    def verify_profile(self, network, account):
        if account["handle"] != ACCOUNTS[network]["handle"]:
            raise RuntimeError(f"Perfil {network} indisponível ou diferente do perfil autorizado.")

    def publish(self, item, url):
        network = item["network"]
        self.publish_calls.append(network)
        self.remote[network] = {
            "id": network,
            "url": url,
            "item": item,
        }
        return network

    def read(self, item):
        if not self.published:
            return {"status": "processing"}
        metrics = {"views": 100, "shares": 4}
        if item["network"] == "instagram":
            metrics["reach"] = 100
        return {
            "status": "published",
            "externalLink": f"https://www.{item['network']}.com/item",
            "sentAt": NOW.isoformat(),
            "metrics": metrics,
        }


class FakeDelivery:
    def __init__(self, root):
        self.root = root
        self.removed = []

    def put(self, item):
        assert (self.root / "social_shorts" / item["package_id"] / "READY_FOR_REVIEW.json").exists()
        return f"https://delivery.example/{item['object']}"

    def remove(self, item):
        self.removed.append(item["network"])


@pytest.fixture
def setup(tmp_path, monkeypatch):
    video = tmp_path / "video.mp4"
    video.write_bytes(b"video fixture")
    digest = sha256_file(video)
    inventory = {
        VIDEO: {
            "asset": str(video),
            "asset_sha256": digest,
            "session_id": "session",
            "candidate_id": "candidate",
        }
    }
    review = {
        "items": [
            {
                "video_id": VIDEO,
                "reviewed_sha256": digest,
                "audio_authorized": True,
                "scene": "humor",
                "reason": "O diálogo explica a cena.",
                "instagram": {"caption": "Cena no Reels", "cover_ms": 1000},
                "tiktok": {"caption": "Cena no TikTok", "cover_ms": 1000},
            }
        ]
    }
    monkeypatch.setattr(social_publication, "_media", lambda source, *_: (video, 20))
    publisher = FakePublisher()
    delivery = FakeDelivery(tmp_path)
    workflow = social_publication.SocialPublication(
        tmp_path,
        publisher,
        delivery,
        ACCOUNTS,
        now=NOW,
    )
    return workflow, publisher, delivery, inventory, review


def test_schedules_then_publishes_each_network_once(setup):
    workflow, publisher, _, inventory, review = setup
    scheduled = workflow.run(inventory, review, publish=True)
    assert {item["status"] for item in scheduled["items"]} == {"SCHEDULED"}
    workflow.now = NOW + timedelta(hours=12)
    workflow.run({}, publish=False)
    assert publisher.publish_calls == ["instagram", "tiktok"]
    publisher.published = True
    result = workflow.run({}, publish=False)
    assert {item["status"] for item in result["items"]} == {"PUBLISHED"}


def test_confirmation_and_metric_provenance(setup):
    workflow, publisher, delivery, inventory, review = setup
    workflow.run(inventory, review, publish=True)
    now = NOW + timedelta(hours=32)
    workflow.now = now
    workflow.run({}, publish=False)
    publisher.published = True
    result = workflow.run(
        {},
        native=[
            {
                "url": "https://www.tiktok.com/item",
                "observed_at": now.isoformat(),
                "metrics": {"completion_rate": 72},
            }
        ],
    )
    assert {item["status"] for item in result["items"]} == {"PUBLISHED"}
    assert set(delivery.removed) == {"instagram"}
    ledger = load_ledger("shorts_performance", base_dir=workflow.learning)
    reach_rate = next(
        value
        for key, value in ledger.items()
        if key.endswith(":instagram:24:shares_per_1000_reach")
    )
    assert reach_rate["observations"][0]["value"] == 40
    completion = next(
        value for key, value in ledger.items() if key.endswith(":tiktok:24:completion_rate")
    )
    assert completion["observations"][0]["source"] == "native"


def test_wrong_destination_prevents_all_writes(setup):
    workflow, publisher, _, inventory, review = setup
    workflow.accounts = {**ACCOUNTS, "tiktok": {"id": "tiktok", "handle": "outra_conta"}}
    with pytest.raises(RuntimeError, match="Perfil tiktok"):
        workflow.run(inventory, review, publish=True)
    assert not publisher.publish_calls


def test_inventory_requires_public_owned_video_and_matching_bytes(setup, monkeypatch, tmp_path):
    _, _, _, records, _ = setup
    row = records[VIDEO]
    store = SimpleNamespace(root=tmp_path / "live_sessions", channel_id="owner")
    monkeypatch.setattr(
        social_inventory,
        "local_shorts",
        lambda _: [
            (VIDEO, row["asset"], row["asset_sha256"], "session", "candidate"),
            ("VCZqik6NCGc", row["asset"], row["asset_sha256"], "session", "candidate"),
            ("ut4r1KKpcjU", row["asset"], "wrong hash", "session", "candidate"),
        ],
    )

    async def get_video(video_id):
        assert video_id != "ut4r1KKpcjU"
        return {
            "channel_id": "owner",
            "privacy_status": "public" if video_id == VIDEO else "private",
            "published_at": NOW.isoformat(),
            "duration_seconds": 20,
        }

    rows = asyncio.run(
        social_inventory.inventory(store, SimpleNamespace(get_video_details=get_video))
    )
    assert [row["video_id"] for row in rows] == [VIDEO]


def test_conversational_cli_uses_social_path(monkeypatch, tmp_path):
    path = tmp_path / "review.json"
    path.write_text("{}")

    async def execute(action, _store, _reader, review, quantity=None, options=None):
        assert (action, review) == ("social_publish", path)
        return {"status": "SCHEDULED"}

    monkeypatch.setattr(social_commands, "execute_social", execute)
    result = CliRunner().invoke(daily, ["publicar nas redes", "--social-review", str(path)])
    assert result.exit_code == 0, result.output
    assert "SCHEDULED" in result.output


def test_tiktok_publication_is_blocked_without_app_audit(monkeypatch, tmp_path):
    from src.infrastructure.social.direct import DirectSocialPublisher, TikTokAuditRequiredError

    monkeypatch.delenv("TIKTOK_PUBLIC_PUBLISHING_AUDITED", raising=False)
    video = tmp_path / "short.mp4"
    video.write_bytes(b"fixture")
    publisher = DirectSocialPublisher(ACCOUNTS, {"instagram": "ig", "tiktok": "tt"})
    with pytest.raises(TikTokAuditRequiredError):
        publisher.publish(
            {"network": "tiktok", "asset": str(video), "caption": "Cena #Games", "cover_ms": 1},
        )


def test_instagram_reel_uses_the_private_signed_url():
    import httpx

    from src.infrastructure.social.direct import DirectSocialPublisher

    def transport(request):
        assert request.url.path.endswith("/instagram/media")
        body = request.content.decode()
        assert "media_type=REELS" in body
        assert "video_url=https%3A%2F%2Fprivate.example%2Fshort.mp4" in body
        assert "caption=Cena+do+jogo" in body
        return httpx.Response(200, json={"id": "container-id"})

    with httpx.Client(transport=httpx.MockTransport(transport)) as http:
        publisher = DirectSocialPublisher(ACCOUNTS, {"instagram": "ig", "tiktok": "tt"}, http)
        assert (
            publisher.publish(
                {"network": "instagram", "account": "instagram", "caption": "Cena do jogo"},
                "https://private.example/short.mp4",
            )
            == "container:container-id"
        )


def test_rejected_item_keeps_the_destination_error():
    from src.infrastructure.social.direct import SocialPublishError

    plain = SocialPublishError("A API da rede social recusou a solicitação (código 36003): vídeo longo demais")
    assert "36003" in social_publication._publish_error_detail(plain)

    response = SimpleNamespace(status_code=400, text='{"error":{"message":"Upload falhou","code":2207026}}')
    chained = SocialPublishError("Falha na comunicação com a API da rede social.")
    cause = RuntimeError("falha de rede")
    cause.response = response
    chained.__cause__ = cause
    detail = social_publication._publish_error_detail(chained)
    assert "HTTP 400" in detail and "2207026" in detail


def _refuse_instagram(publisher):
    from src.infrastructure.social.direct import SocialPublishError

    accept = publisher.publish

    def publish(item, url):
        if item["network"] == "instagram":
            publisher.publish_calls.append("instagram")
            raise SocialPublishError("recusado")
        return accept(item, url)

    publisher.publish = publish
    return accept


def test_refused_reel_is_retried_without_the_inventory_up_to_the_limit(setup):
    workflow, publisher, _, inventory, review = setup
    _refuse_instagram(publisher)
    workflow.run(inventory, review, publish=True)
    workflow.now = NOW + timedelta(hours=12)
    for _ in range(5):
        workflow.run({}, publish=True)
        workflow.now += timedelta(minutes=5)
    assert publisher.publish_calls.count("instagram") == social_publication.MAX_SEND_ATTEMPTS


def test_old_refusals_are_never_retried_by_surprise(setup):
    workflow, publisher, _, inventory, review = setup
    accept = _refuse_instagram(publisher)
    workflow.run(inventory, review, publish=True)
    workflow.now = NOW + timedelta(hours=12)
    workflow.run({}, publish=True)
    publisher.publish = accept
    workflow.now += social_publication.RETRY_WINDOW + timedelta(minutes=1)
    workflow.run({}, publish=True)
    assert publisher.publish_calls.count("instagram") == 1
    # A record written before this rule has no release mark and stays as it is.
    legacy = {"network": "instagram", "status": "REJECTED"}
    assert not social_publication.recoverable(legacy, workflow.now)


def test_scheduler_keeps_the_limit_for_shorts_that_are_in_the_inventory(setup):
    workflow, publisher, _, inventory, review = setup
    _refuse_instagram(publisher)
    workflow.run(inventory, review, publish=True)
    workflow.now = NOW + timedelta(hours=12)
    for _ in range(5):
        workflow.run(inventory, {"items": []}, publish=True)
        workflow.now += timedelta(minutes=5)
    assert publisher.publish_calls.count("instagram") == social_publication.MAX_SEND_ATTEMPTS
    # An order that names the Short still sends it again.
    workflow.run(inventory, review, publish=True)
    assert publisher.publish_calls.count("instagram") == social_publication.MAX_SEND_ATTEMPTS + 1
