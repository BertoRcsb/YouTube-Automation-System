"""Spec 010: batch of Reels from the channel's best already-public Shorts."""

import json
from datetime import UTC, date, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner

from src.application.services import social_backfill, social_inventory, social_publication
from src.application.services.daily_session_store import SAO_PAULO, write_json
from src.application.services.publication_schedule import social_backfill_policy
from src.application.services.shorts_visual_evidence import sha256_file
from src.infrastructure.youtube.youtube_analytics_client import YouTubeAnalyticsClient
from src.infrastructure.youtube.youtube_client import YouTubeApiError
from src.interfaces.cli.daily_commands import daily, parse_order

CHANNEL = "UCchannel"
NOW = datetime(2026, 12, 8, 19, 30, tzinfo=UTC)  # 16:30 BRT
ACCOUNTS = {"instagram": {"id": "ig-1", "handle": "gameplay_do_berto"}}
POLICY = {
    "game": "Arma Reforger",
    "times": ["12:00", "19:00"],
    "max_items": 14,
    "instagram_max_seconds": 39,
    "lookback_days": 365,
}
VIDEOS = [f"vid{i:08d}"[:11] for i in range(1, 9)]


def _brt(value):
    return social_inventory.instant(value).astimezone(SAO_PAULO).strftime("%d %H:%M")


def _matcher(text):
    return {"display_name": "Arma Reforger"} if "reforger" in text.lower() else None


# --- policy and ranking source -------------------------------------------------


def test_policy_is_read_and_validated():
    policy = social_backfill_policy()
    assert policy["times"] == ["12:00", "19:00"] and policy["max_items"] >= 1
    with pytest.raises(ValueError):
        social_backfill_policy({})
    with pytest.raises(ValueError):
        social_backfill_policy({"social_backfill": {**POLICY, "times": ["25:00"]}})
    with pytest.raises(ValueError):
        social_backfill_policy({"social_backfill": {**POLICY, "max_items": 0}})


@pytest.mark.asyncio
async def test_get_top_shorts_uses_the_official_shorts_classification():
    with patch("src.infrastructure.youtube.youtube_analytics_client.build") as build:
        service = MagicMock()
        build.return_value = service
        client = YouTubeAnalyticsClient(MagicMock())
        query = service.reports.return_value.query
        query.return_value.execute.return_value = {
            "columnHeaders": [{"name": "video"}, {"name": "views"}],
            "rows": [["a", 10], ["b", 5]],
        }
        rows = await client.get_top_shorts(date(2026, 1, 1), date(2026, 12, 8), max_results=500)
    assert rows == [{"video": "a", "views": 10}, {"video": "b", "views": 5}]
    kwargs = query.call_args.kwargs
    assert kwargs["filters"] == "creatorContentType==shorts"
    assert kwargs["sort"] == "-views" and kwargs["maxResults"] == 200


class FakeAnalytics:
    def __init__(self, ids):
        self.ids = ids

    async def get_top_shorts(self, start, end, *, max_results):
        return [{"video": video, "views": 1000 - i} for i, video in enumerate(self.ids)]


class FakeYoutube:
    def __init__(self, details):
        self.details = details

    async def get_video_details(self, video_id):
        if video_id not in self.details:
            raise YouTubeApiError("Video not found")
        return self.details[video_id]


def _detail(**changes):
    return {
        "channel_id": CHANNEL,
        "privacy_status": "public",
        "duration_seconds": 40,
        "published_at": "2026-11-01T10:00:00Z",
        "title": "Cena | Arma Reforger PS5",
        "tags": [],
        **changes,
    }


@pytest.mark.asyncio
async def test_ranking_keeps_only_own_public_short_videos_of_the_game():
    ids = [
        "ok1aaaaaaaa",
        "otherchan01",
        "private0001",
        "toolong0001",
        "othergame01",
        "excluded001",
        "missing0001",
        "ok2aaaaaaaa",
        "ok3aaaaaaaa",
    ]
    youtube = FakeYoutube(
        {
            "ok1aaaaaaaa": _detail(),
            "otherchan01": _detail(channel_id="UCother"),
            "private0001": _detail(privacy_status="private"),
            "toolong0001": _detail(duration_seconds=181),
            "othergame01": _detail(title="Ghost Recon", tags=["gaming"]),
            "excluded001": _detail(),
            "ok2aaaaaaaa": _detail(title="X", tags=["Arma Reforger"]),
            "ok3aaaaaaaa": _detail(),
        }
    )
    ranked = await social_backfill.rank_candidates(
        FakeAnalytics(ids),
        youtube,
        channel_id=CHANNEL,
        game="Arma Reforger",
        matcher=_matcher,
        limit=2,
        exclude={"excluded001"},
        today=date(2026, 12, 8),
    )
    assert [row["video_id"] for row in ranked] == ["ok1aaaaaaaa", "ok2aaaaaaaa"]
    assert ranked[0]["views"] == 1000 and ranked[0]["duration"] == 40


# --- download and registry -----------------------------------------------------


class FakeDownloader:
    def __init__(self, fail=()):
        self.fail = set(fail)
        self.calls = []

    def download_vod(self, video_id, target, *, min_height):
        from src.infrastructure.video.ytdlp_downloader import YtDlpError

        self.calls.append(video_id)
        if video_id in self.fail:
            raise YtDlpError("boom")
        Path(target).parent.mkdir(parents=True, exist_ok=True)
        Path(target).write_bytes(video_id.encode())
        return Path(target)


def _probe(width=1080, height=1920, audio=True):
    return lambda path: SimpleNamespace(
        width=width, height=height, has_audio=audio, duration_seconds=30
    )


def test_download_registers_the_hash_and_rejects_non_vertical_files(tmp_path):
    video = {"video_id": "ok1aaaaaaaa", "duration": 30, "title": "t", "views": 9}
    row = social_backfill.download_short(
        video, tmp_path, downloader=FakeDownloader(), probe=_probe()
    )
    assert Path(row["asset"]).is_file() and row["asset_sha256"] == sha256_file(Path(row["asset"]))

    with pytest.raises(social_backfill.BackfillError):
        social_backfill.download_short(
            {"video_id": "wide0000000", "duration": 30},
            tmp_path,
            downloader=FakeDownloader(),
            probe=_probe(width=1920, height=1080),
        )
    assert not (social_backfill.backfill_dir(tmp_path) / "wide0000000.mp4").exists()
    with pytest.raises(social_backfill.BackfillError):
        social_backfill.download_short(
            {"video_id": "mute0000000", "duration": 30},
            tmp_path,
            downloader=FakeDownloader(),
            probe=_probe(audio=False),
        )


def test_rejects_720p_vertical(tmp_path):
    with pytest.raises(social_backfill.BackfillError):
        social_backfill.download_short(
            {"video_id": "low00000000", "duration": 30},
            tmp_path,
            downloader=FakeDownloader(),
            probe=_probe(width=720, height=1280),
        )


def test_one_failed_download_does_not_stop_the_batch(tmp_path):
    ranked = [
        {"video_id": v, "duration": 30} for v in ("aaaaaaaaaaa", "bbbbbbbbbbb", "ccccccccccc")
    ]
    result = social_backfill.prepare_batch(
        ranked, tmp_path, downloader=FakeDownloader(fail={"bbbbbbbbbbb"}), probe=_probe()
    )
    assert set(result["registry"]["items"]) == {"aaaaaaaaaaa", "ccccccccccc"}
    assert list(result["failed"]) == ["bbbbbbbbbbb"]
    assert set(social_backfill.load_registry(tmp_path)["items"]) == {"aaaaaaaaaaa", "ccccccccccc"}


def test_existing_valid_file_is_not_downloaded_again(tmp_path):
    video = {"video_id": "ok1aaaaaaaa", "duration": 30}
    downloader = FakeDownloader()
    social_backfill.download_short(video, tmp_path, downloader=downloader, probe=_probe())
    social_backfill.download_short(video, tmp_path, downloader=downloader, probe=_probe())
    assert downloader.calls == ["ok1aaaaaaaa"]


def test_draft_review_cannot_publish_as_is_and_trims_long_clips():
    rows = [
        {"video_id": "a", "duration": 70, "asset_sha256": "h1", "title": "t", "views": 5},
        {"video_id": "b", "duration": 30, "asset_sha256": "h2", "title": "u", "views": 4},
    ]
    review = social_backfill.draft_review(rows, POLICY)
    first, second = review["items"]
    assert first["audio_authorized"] is False and second["audio_authorized"] is False
    assert first["instagram"]["end_seconds"] == 39
    assert "end_seconds" not in second["instagram"]
    assert first["instagram"]["caption"] == ""


@pytest.mark.asyncio
async def test_registry_feeds_inventory_but_never_the_default_inventory(tmp_path):
    storage = tmp_path / "storage"
    row = social_backfill.download_short(
        {"video_id": "ok1aaaaaaaa", "duration": 30, "title": "t"},
        storage,
        downloader=FakeDownloader(),
        probe=_probe(),
    )
    social_backfill.prepare_batch(
        [{"video_id": "ok1aaaaaaaa", "duration": 30}],
        storage,
        downloader=FakeDownloader(),
        probe=_probe(),
    )
    store = SimpleNamespace(root=storage / "live_sessions", channel_id=CHANNEL, all=lambda: [])
    youtube = FakeYoutube({"ok1aaaaaaaa": _detail(duration_seconds=30)})

    batch = await social_inventory.inventory(
        store, youtube, None, sources=social_backfill.registry_sources(storage)
    )
    assert [r["video_id"] for r in batch] == ["ok1aaaaaaaa"]
    assert batch[0]["asset_sha256"] == row["asset_sha256"]
    assert batch[0]["session_id"] == "backfill"
    # The normal flow's inventory ignores the registry: the automatic scheduler can never
    # publish a batch Short with its automatic caption.
    assert await social_inventory.inventory(store, youtube, None) == []

    Path(row["asset"]).write_bytes(b"tampered")
    assert (
        await social_inventory.inventory(
            store, youtube, None, sources=social_backfill.registry_sources(storage)
        )
        == []
    )


# --- slots ---------------------------------------------------------------------


def test_backfill_slots_two_per_day_skip_past_and_busy_slots():
    slots = social_publication._backfill_slots(NOW, [], 4, ["12:00", "19:00"])
    assert [_brt(s) for s in slots] == ["08 19:00", "09 12:00", "09 19:00", "10 12:00"]

    busy = [{"status": "scheduled", "dueAt": slots[1]}]
    again = social_publication._backfill_slots(NOW, busy, 3, ["12:00", "19:00"])
    assert [_brt(s) for s in again] == ["08 19:00", "09 19:00", "10 12:00"]

    # A slot less than 15 minutes ahead is skipped.
    close = datetime(2026, 12, 8, 21, 50, tzinfo=UTC)  # 18:50 BRT
    assert _brt(social_publication._backfill_slots(close, [], 1, ["19:00"])[0]) == "09 19:00"


# --- the batch itself ----------------------------------------------------------


class FakePublisher:
    def __init__(self):
        self.published = []

    def verify_profile(self, network, account):
        assert account == ACCOUNTS[network]

    def publish(self, item, url):
        self.published.append(item["video_id"])
        return f"container:{item['video_id']}"

    def read(self, item):
        return {
            "status": "published",
            "externalLink": f"https://www.instagram.com/reel/{item['video_id']}/",
            "sentAt": NOW.isoformat(),
        }


@pytest.fixture
def batch(tmp_path, monkeypatch):
    storage = tmp_path / "storage"
    inventory = {}
    rows = []
    for video_id in VIDEOS[:6]:
        asset = tmp_path / f"{video_id}.mp4"
        asset.write_bytes(video_id.encode())
        digest = sha256_file(asset)
        inventory[video_id] = {
            "video_id": video_id,
            "asset": str(asset),
            "asset_sha256": digest,
            "session_id": "backfill",
            "candidate_id": f"backfill-{video_id}",
        }
        rows.append(
            {
                "video_id": video_id,
                "reviewed_sha256": digest,
                "audio_authorized": True,
                "scene": "cena revisada por quadros",
                "reason": "um dos melhores Shorts do canal",
                "instagram": {"caption": f"Legenda {video_id} #armareforger", "cover_ms": 1000},
            }
        )
    lengths = {"seconds": 30}
    monkeypatch.setattr(
        social_publication,
        "_media",
        lambda source, output, variant: (Path(source), lengths["seconds"]),
    )
    # One Short already published: the pilot rule (a single first post) is over.
    write_json(
        storage / "social_shorts" / "state.json",
        {
            "items": {
                "old:instagram:ig-1": {
                    "key": "old:instagram:ig-1",
                    "video_id": "old00000000",
                    "network": "instagram",
                    "status": "PUBLISHED",
                    "due_at": "2026-12-08T02:30:00+00:00",
                }
            }
        },
    )
    publisher = FakePublisher()

    def workflow(now=NOW):
        return social_publication.SocialPublication(
            storage,
            publisher,
            None,
            ACCOUNTS,
            destination={"provider": "direct-official-api"},
            now=now,
        )

    return SimpleNamespace(
        storage=storage,
        inventory=inventory,
        review={"items": rows},
        publisher=publisher,
        workflow=workflow,
        lengths=lengths,
    )


def _state(batch):
    return json.loads((batch.storage / "social_shorts" / "state.json").read_text())["items"]


def test_batch_schedules_two_reels_per_day_on_instagram_only(batch):
    result = batch.workflow().run(batch.inventory, batch.review, publish=True, backfill=POLICY)
    items = [i for i in result["items"] if i["video_id"] != "old00000000"]
    assert [i["video_id"] for i in items] == VIDEOS[:6]
    assert [_brt(i["due_at"]) for i in items] == [
        "08 19:00",
        "09 12:00",
        "09 19:00",
        "10 12:00",
        "10 19:00",
        "11 12:00",
    ]
    assert {i["network"] for i in items} == {"instagram"}
    assert {i["status"] for i in items} == {"SCHEDULED"}
    assert batch.publisher.published == []
    package_id = next(i for i in _state(batch).values() if i["video_id"] == VIDEOS[0])["package_id"]
    package = json.loads(
        (batch.storage / "social_shorts" / package_id / "READY_FOR_REVIEW.json").read_text()
    )
    assert package["owner_order"] == "publicar lote nas redes"
    first = package["items"][f"{VIDEOS[0]}:instagram:ig-1"]
    assert "12:00, 19:00" in first["timing_evidence"]


def test_batch_respects_max_items_and_does_not_repeat_a_registered_short(batch):
    batch.workflow().run(
        batch.inventory, batch.review, publish=True, backfill={**POLICY, "max_items": 2}
    )
    assert len([k for k in _state(batch) if not k.startswith("old")]) == 2
    batch.workflow().run(
        batch.inventory, batch.review, publish=True, backfill={**POLICY, "max_items": 2}
    )
    # The two already registered are skipped; two new ones follow.
    assert len([k for k in _state(batch) if not k.startswith("old")]) == 4


def test_scheduler_publishes_due_items_with_an_empty_inventory(batch):
    batch.workflow().run(batch.inventory, batch.review, publish=True, backfill=POLICY)
    later = datetime(2026, 12, 9, 16, 0, tzinfo=UTC)  # 13:00 BRT on the 9th: two are due
    # The automatic scheduler has no batch in its inventory and no review of its own.
    first = batch.workflow(later).run({}, None, publish=True)
    published = _state(batch)
    assert batch.publisher.published == VIDEOS[:2]
    assert {published[f"{v}:instagram:ig-1"]["status"] for v in VIDEOS[:2]} == {"PUBLISHED"}
    assert first["status"] == "SOCIAL_STATUS"


def test_clip_over_the_direct_upload_limit_is_refused_before_any_state_change(batch):
    batch.lengths["seconds"] = 55
    before = _state(batch)
    with pytest.raises(ValueError, match="aceita até 39 s"):
        batch.workflow().run(batch.inventory, batch.review, publish=True, backfill=POLICY)
    assert _state(batch) == before


def test_unreviewed_clips_are_not_scheduled(batch):
    batch.review["items"][0]["audio_authorized"] = False
    batch.review["items"][1]["reviewed_sha256"] = "stale"
    batch.workflow().run(
        batch.inventory, batch.review, publish=True, backfill={**POLICY, "max_items": 3}
    )
    scheduled = {i["video_id"] for i in _state(batch).values()}
    assert VIDEOS[0] not in scheduled and VIDEOS[1] not in scheduled
    assert {VIDEOS[2], VIDEOS[3], VIDEOS[4]} <= scheduled


def test_batch_requires_the_instagram_profile(batch, tmp_path):
    workflow = social_publication.SocialPublication(
        batch.storage,
        batch.publisher,
        None,
        {"tiktok": {"id": "tt", "handle": "x"}},
        now=NOW,
    )
    batch.publisher.verify_profile = lambda *_: None
    with pytest.raises(ValueError, match="Instagram"):
        workflow.run(batch.inventory, batch.review, publish=True, backfill=POLICY)


def test_normal_flow_keeps_its_one_per_day_cap_and_order(batch):
    batch.workflow().run(batch.inventory, batch.review, publish=True)
    items = [i for i in _state(batch).values() if i["video_id"] != "old00000000"]
    assert len(items) == 6
    assert {_brt(i["due_at"])[-5:] for i in items} == {"19:00"}  # the normal window only
    days = [_brt(i["due_at"])[:2] for i in items]
    assert len(days) == len(set(days))  # one per calendar day
    package_id = items[0]["package_id"]
    package = json.loads(
        (batch.storage / "social_shorts" / package_id / "READY_FOR_REVIEW.json").read_text()
    )
    assert package["owner_order"] == "publicar nas redes"


# --- CLI -----------------------------------------------------------------------


def test_new_orders_are_recognised():
    assert parse_order("preparar lote nas redes")[0] == "social_backfill_prepare"
    assert parse_order("Publicar lote nas redes.")[0] == "social_backfill_publish"
    assert parse_order("publicar nas redes")[0] == "social_publish"


def test_cli_routes_the_batch_orders(monkeypatch, tmp_path):
    calls = []

    async def fake(action, store, read_youtube, review_path=None, quantity=None, options=None):
        calls.append((action, review_path, quantity))
        return {"status": "OK"}

    monkeypatch.setattr("src.interfaces.cli.social_commands.execute_social", fake)
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    review = tmp_path / "review.json"
    review.write_text("{}")
    runner = CliRunner()
    assert runner.invoke(daily, ["preparar lote nas redes", "--quantidade", "5"]).exit_code == 0
    assert (
        runner.invoke(daily, ["publicar lote nas redes", "--social-review", str(review)]).exit_code
        == 0
    )
    assert calls == [
        ("social_backfill_prepare", None, 5),
        ("social_backfill_publish", review, None),
    ]
    refused = runner.invoke(daily, ["publicar nas redes", "--quantidade", "3"])
    assert "--quantidade" in refused.output
    assert len(calls) == 2


def test_cancel_archives_only_unsent_batch_items_and_allows_rescheduling(batch):
    batch.workflow().run(
        batch.inventory, batch.review, publish=True, backfill={**POLICY, "max_items": 2}
    )
    state_path = batch.storage / "social_shorts" / "state.json"
    state = json.loads(state_path.read_text())
    sent = f"{VIDEOS[0]}:instagram:ig-1"
    state["items"][sent]["remote_id"] = "container:1"  # already sent: must stay
    state["items"][sent]["status"] = "SUBMITTED"
    write_json(state_path, state)

    result = social_publication.cancel_backfill(batch.storage, NOW)
    assert result["cancelled"] == [VIDEOS[1]]
    after = json.loads(state_path.read_text())
    assert set(after["items"]) == {"old:instagram:ig-1", sent}
    assert after["archived"][0]["status"] == "CANCELLED"
    assert after["archived"][0]["video_id"] == VIDEOS[1]

    # The cancelled Short can be reviewed and scheduled again.
    batch.workflow().run(
        batch.inventory, batch.review, publish=True, backfill={**POLICY, "max_items": 3}
    )
    assert f"{VIDEOS[1]}:instagram:ig-1" in json.loads(state_path.read_text())["items"]


def test_cancel_order_is_recognised():
    assert parse_order("cancelar lote nas redes")[0] == "social_backfill_cancel"


def test_republish_now_archives_published_posts_and_publishes_everything(batch):
    batch.workflow().run(
        batch.inventory, batch.review, publish=True, backfill={**POLICY, "max_items": 2}
    )
    later = datetime(2026, 12, 9, 16, 0, tzinfo=UTC)
    batch.workflow(later).run({}, None, publish=True)  # both are published now
    assert batch.publisher.published == VIDEOS[:2]

    policy = {**POLICY, "republish": True, "immediate": True, "max_items": 6}
    batch.workflow(later).run(batch.inventory, batch.review, publish=True, backfill=policy)
    state = json.loads((batch.storage / "social_shorts" / "state.json").read_text())
    archived = {a["video_id"]: a for a in state["archived"]}
    assert set(archived) == set(VIDEOS[:2])
    assert {a["status"] for a in archived.values()} == {"SUPERSEDED"}
    assert {a["previous_status"] for a in archived.values()} == {"PUBLISHED"}
    items = {k: v for k, v in state["items"].items() if not k.startswith("old")}
    assert len(items) == 6  # the pilot rule did not shrink the batch to one
    assert {v["due_at"] for v in items.values()} == {"2026-12-09T16:01:00+00:00"}

    batch.workflow(datetime(2026, 12, 9, 16, 6, tzinfo=UTC)).run({}, None, publish=True)
    assert sorted(batch.publisher.published) == sorted(VIDEOS[:2] * 2 + VIDEOS[2:6])


def test_republish_is_refused_while_a_send_is_in_progress(batch):
    batch.workflow().run(
        batch.inventory, batch.review, publish=True, backfill={**POLICY, "max_items": 1}
    )
    state_path = batch.storage / "social_shorts" / "state.json"
    state = json.loads(state_path.read_text())
    key = f"{VIDEOS[0]}:instagram:ig-1"
    state["items"][key]["status"] = "SUBMITTED"
    write_json(state_path, state)
    with pytest.raises(ValueError, match="envio em andamento"):
        batch.workflow().run(
            batch.inventory,
            batch.review,
            publish=True,
            backfill={**POLICY, "republish": True, "immediate": True},
        )
    assert json.loads(state_path.read_text())["items"][key]["status"] == "SUBMITTED"


def test_a_clip_already_trimmed_passes_even_if_youtube_reports_a_longer_original(batch):
    batch.inventory[VIDEOS[0]]["duration"] = 43  # the YouTube original; the file is 30 s
    batch.workflow().run(
        batch.inventory, batch.review, publish=True, backfill={**POLICY, "max_items": 1}
    )
    assert f"{VIDEOS[0]}:instagram:ig-1" in _state(batch)
