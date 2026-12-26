from datetime import UTC, datetime

import pytest

from src.application.graphs.daily_graph import run_post_live

SCHEDULE = {
    "timezone": "America/Sao_Paulo",
    "shorts": {"time": "20:00", "start_offset_days": 1, "step_days": 1},
    "cuts": {"time": "12:00", "start_offset_days": 1},
    "gameplay": {"time": "12:00", "start_offset_days": 2},
}


class FakeStore:
    def __init__(self, tmp_path, candidates):
        self.tmp = tmp_path
        self.root = tmp_path
        self.data = {
            "session_id": "S",
            "channel_id": "UCx",
            "date": "2099-01-01",
            "candidates": candidates,
        }

    def directory(self, _sid):
        return self.tmp

    def load(self, _sid):
        return self.data

    def all(self):
        return [self.data]


class FakeWorkflow:
    def __init__(self, tmp_path, *, with_source):
        cands = {
            f"s{i}": {"kind": "shorts", "report": {"status": "READY_FOR_REVIEW"}} for i in range(2)
        }
        cands["c"] = {"kind": "cuts", "report": {"status": "READY_FOR_REVIEW"}}
        cands["g"] = {"kind": "gameplay", "report": {"status": "READY_FOR_REVIEW"}}
        self.store = FakeStore(tmp_path, cands)
        self.source = {"path": "x.mp4"} if with_source else None
        self.calls = []
        self.published = None

    async def read_client(self):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock

        client = AsyncMock()
        client.get_authenticated_channel.return_value = SimpleNamespace(
            youtube_channel_id="UCx", uploads_playlist_id="uploads"
        )
        client.list_channel_videos.return_value = ([], 1)
        client.enrich_video_metadata.return_value = {}
        return client

    def finish(self, sid, *, sources, live_id):
        self.calls.append(("finish", [str(s) for s in sources]))
        if sources:
            self.source = {"path": str(sources[0])}
        return {"session_id": sid, "live_id": live_id or "LIVEID12345", "source": self.source}

    def prepare_media(self, sid, *, kinds, sources, required_studio, **extra):
        self.calls.append(("media", tuple(kinds)))
        self.media_extra = extra
        return {"formats": {k: {"status": "READY_FOR_REVIEW"} for k in kinds}}

    def publish(self, sid, **kw):
        self.calls.append(("publish",))
        self.published = kw
        return {"status": "LOTE_PROCESSADO"}


def _run(wf, **kw):
    kw.setdefault("no_publish", False)
    kw.setdefault("schedule", SCHEDULE)
    return run_post_live(
        wf,
        session_id="S",
        live_id="LIVEID12345",
        sources=[],
        wait_seconds=0,
        publication_factory=lambda: object(),
        **kw,
    )


def test_downloads_vod_prepares_and_schedules_in_staggered_slots(tmp_path):
    wf = FakeWorkflow(tmp_path, with_source=False)
    fetched = []

    def fetch(live_id, session_dir, *, verify_owner, wait_seconds):
        fetched.append(live_id)
        return {"path": str(tmp_path / "live.mp4")}

    result = _run(wf, fetch_vod=fetch)
    assert fetched == ["LIVEID12345"]
    assert [c[0] for c in wf.calls] == ["finish", "finish", "media", "publish"]
    slots = wf.published["slots"]
    assert set(slots) == {"s0", "s1", "c", "g"}
    parsed = {k: datetime.fromisoformat(v) for k, v in slots.items()}
    assert parsed["s0"].date() != parsed["s1"].date()  # one short per day
    assert all(v.tzinfo and v.astimezone(UTC) for v in parsed.values())
    assert result["status"] == "PUBLICAÇÃO_PROCESSADA"


SHORTS_ONLY = {**SCHEDULE, "post_live": {"formats": ["shorts"], "shorts_per_live": 1}}


def test_post_live_policy_prepares_and_publishes_only_shorts(tmp_path):
    """Spec 007 CA-06: formats and Shorts per live come from the schedule."""
    wf = FakeWorkflow(tmp_path, with_source=True)
    _run(wf, schedule=SHORTS_ONLY)
    assert ("media", ("shorts",)) in wf.calls
    assert wf.media_extra == {"shorts_limit": 1}
    assert tuple(wf.published["kinds"]) == ("shorts",)
    assert set(wf.published["slots"]) == {"s0", "s1"}


def test_without_post_live_key_the_three_formats_and_old_limit_remain(tmp_path):
    """Spec 007 CA-06: a schedule without `post_live` behaves as before."""
    from src.application.graphs.daily_graph import DERIVATIVE_FORMATS

    wf = FakeWorkflow(tmp_path, with_source=True)
    _run(wf)
    assert DERIVATIVE_FORMATS == ("shorts", "cuts", "gameplay")  # still the code default
    assert ("media", DERIVATIVE_FORMATS) in wf.calls
    assert wf.media_extra == {}
    assert tuple(wf.published["kinds"]) == DERIVATIVE_FORMATS
    assert set(wf.published["slots"]) == {"s0", "s1", "c", "g"}


def test_invalid_post_live_policy_stops_before_any_step(tmp_path):
    wf = FakeWorkflow(tmp_path, with_source=True)
    with pytest.raises(ValueError, match="post_live"):
        _run(wf, schedule={**SCHEDULE, "post_live": {"formats": ["lives"]}})
    assert wf.calls == []


def test_no_publish_stops_before_remote_write(tmp_path):
    wf = FakeWorkflow(tmp_path, with_source=True)
    result = _run(wf, no_publish=True)
    assert [c[0] for c in wf.calls] == ["finish", "media"]
    assert wf.published is None and result["status"] == "LOCAL_READY_FOR_REVIEW"


def test_vod_failure_blocks_with_message(tmp_path):
    wf = FakeWorkflow(tmp_path, with_source=False)

    def fetch(*a, **k):
        raise RuntimeError("VOD ainda não disponível em HD")

    result = _run(wf, fetch_vod=fetch)
    assert result["status"] == "AGUARDANDO_MÍDIA_ORIGINAL_OU_EXPORTAÇÃO"
    assert "HD" in result["blockers"][0]
    assert [c[0] for c in wf.calls] == ["finish"]


def test_recoverable_publication_stop_is_resumed_once_on_the_same_candidate(tmp_path):
    from src.application.graphs.daily_graph import publish_in_slots

    wf = FakeWorkflow(tmp_path, with_source=True)
    calls = []

    def publish(sid, **kw):
        calls.append(kw["candidate_id"])
        if kw["candidate_id"] is None:
            return {
                "results": {
                    "s0": {"status": "PENDENTE"},
                    "s1": {"status": "SCHEDULED"},
                    "c": {"status": "FAILED_BLOCKING"},
                }
            }
        return {"results": {kw["candidate_id"]: {"status": "SCHEDULED", "video_id": "AAAAAAAAAAA"}}}

    wf.publish = publish
    out = publish_in_slots(
        wf, "S", object(), kinds=(), wait_seconds=0, schedule=SCHEDULE, resume_delay=0
    )
    assert calls == [None, "s0"]
    assert out["publish"]["results"]["s0"]["status"] == "SCHEDULED"
    assert out["publish"]["results"]["c"]["status"] == "FAILED_BLOCKING"


def test_resumed_candidate_adds_its_studio_tasks_to_the_result(tmp_path):
    """Spec 007 RF-11: the result lists the task of a Short that only closed on the resume."""
    from src.application.graphs.daily_graph import publish_in_slots

    wf = FakeWorkflow(tmp_path, with_source=True)

    def publish(sid, **kw):
        if kw["candidate_id"] is None:
            return {
                "results": {"s0": {"status": "PENDENTE"}, "s1": {"status": "SCHEDULED"}},
                "tarefas_studio": [{"candidate_id": "s1"}],
            }
        return {
            "results": {"s0": {"status": "SCHEDULED"}},
            "tarefas_studio": [{"candidate_id": "s0"}],
        }

    wf.publish = publish
    out = publish_in_slots(
        wf, "S", object(), kinds=(), wait_seconds=0, schedule=SCHEDULE, resume_delay=0
    )
    assert [task["candidate_id"] for task in out["publish"]["tarefas_studio"]] == ["s1", "s0"]


def _authorized_short(publish_at):
    return {
        "kind": "shorts",
        "report": {"status": "READY_FOR_REVIEW"},
        "order_id": "order",
        "release": {"publish_at": publish_at.isoformat()},
    }


def test_stale_previous_slot_is_reassigned(tmp_path):
    """Spec 007 CA-08: a previous slot is reused only while at least MIN_LEAD ahead."""
    from datetime import timedelta

    from src.application.graphs.daily_graph import publish_in_slots
    from src.application.services.publication_schedule import MIN_LEAD

    now = datetime.now(UTC)
    ahead = now.replace(microsecond=0) + timedelta(days=2)
    wf = FakeWorkflow(tmp_path, with_source=True)
    wf.store.data["candidates"] = {
        "past": _authorized_short(now - timedelta(hours=1)),
        "soon": _authorized_short(now + timedelta(minutes=5)),  # ahead, but inside MIN_LEAD
        "ahead": _authorized_short(ahead),
    }

    out = publish_in_slots(
        wf, "S", object(), kinds=(), wait_seconds=0, schedule=SCHEDULE, resume_delay=0
    )

    slots = {key: datetime.fromisoformat(value) for key, value in out["slots"].items()}
    assert slots["ahead"] == ahead  # a slot that is still valid stays where it was
    for key in ("past", "soon"):
        assert slots[key] - now >= MIN_LEAD, key
    assert len(set(slots.values())) == 3
    assert wf.published["slots"] == out["slots"]  # what `publish` receives is the new slot


@pytest.mark.parametrize("unreadable", ["amanhã cedo", "2099-01-05T12:00:00"])
def test_unreadable_or_naive_previous_slot_is_reassigned(tmp_path, unreadable):
    from src.application.graphs.daily_graph import publish_in_slots

    wf = FakeWorkflow(tmp_path, with_source=True)
    wf.store.data["candidates"] = {
        "s": {
            "kind": "shorts",
            "report": {"status": "READY_FOR_REVIEW"},
            "order_id": "order",
            "release": {"publish_at": unreadable},
        }
    }
    out = publish_in_slots(
        wf, "S", object(), kinds=(), wait_seconds=0, schedule=SCHEDULE, resume_delay=0
    )
    assert out["slots"]["s"] != unreadable
    assert datetime.fromisoformat(out["slots"]["s"]).tzinfo is not None


def test_reassigned_item_leaves_its_stale_slot_free(tmp_path, monkeypatch):
    """The slot an item leaves is no longer occupied, so it cannot fill its day (max_per_day)."""
    from datetime import timedelta

    from src.application.graphs import daily_graph

    now = datetime.now(UTC).replace(microsecond=0)
    stale, ahead = now - timedelta(hours=1), now + timedelta(days=2)
    wf = FakeWorkflow(tmp_path, with_source=True)
    wf.store.data["candidates"] = {
        "past": _authorized_short(stale),
        "ahead": _authorized_short(ahead),
    }
    # Another session holding the same key and time keeps its slot.
    other = {"session_id": "other", "candidates": {"past": _authorized_short(stale)}}
    seen = {}
    real = daily_graph.assign_slots

    def spy(kinds, **kwargs):
        seen["taken"] = list(kwargs["taken"])
        return real(kinds, **kwargs)

    monkeypatch.setattr(daily_graph, "assign_slots", spy)
    daily_graph.publish_in_slots(
        wf, "S", object(), kinds=(), wait_seconds=0, schedule=SCHEDULE, resume_delay=0
    )
    assert seen["taken"] == [ahead]

    wf.store.all = lambda: [wf.store.data, other]
    daily_graph.publish_in_slots(
        wf, "S", object(), kinds=(), wait_seconds=0, schedule=SCHEDULE, resume_delay=0
    )
    assert seen["taken"] == [ahead, stale]


@pytest.mark.parametrize("no_publish", [False, True])
def test_berto_post_live_never_creates_publication_and_only_prepares_one_short(
    tmp_path, no_publish
):
    from src.application.graphs.daily_graph import BERTO_EDITORIAL_CHANNEL_ID

    wf = FakeWorkflow(tmp_path, with_source=True)
    wf.store.data["channel_id"] = BERTO_EDITORIAL_CHANNEL_ID
    wf.store.channel_id = BERTO_EDITORIAL_CHANNEL_ID
    wf.store.data["candidates"] = {}

    def forbidden():
        pytest.fail("Berto post-live must not build a publication client")

    result = run_post_live(
        wf,
        session_id="S",
        live_id="LIVEID12345",
        sources=[],
        wait_seconds=0,
        publication_factory=forbidden,
        no_publish=no_publish,
        schedule=SCHEDULE,
    )
    assert wf.calls == [("finish", []), ("media", ("shorts",))]
    assert wf.media_extra == {"shorts_limit": 1}
    assert result["status"] == "SHORT_SELECTION_UNVERIFIED"
    assert result["publish"] is None and result["slots"] is None


def test_post_live_identity_mismatch_stops_before_finish(tmp_path):
    from src.application.graphs.daily_graph import BERTO_EDITORIAL_CHANNEL_ID

    wf = FakeWorkflow(tmp_path, with_source=True)
    wf.store.channel_id = BERTO_EDITORIAL_CHANNEL_ID
    with pytest.raises(ValueError, match="correspondem"):
        _run(wf)
    assert wf.calls == []


@pytest.mark.parametrize(
    "selection,expected,status",
    [
        (["new"], ["new"], None),
        (["new", "s0"], [], "SHORT_SELECTION_UNVERIFIED"),
        ([], [], "SHORT_SELECTION_UNVERIFIED"),
        (["absent"], [], "SHORT_SELECTION_UNVERIFIED"),
    ],
)
def test_berto_social_only_current_short(tmp_path, monkeypatch, selection, expected, status):
    from src.application.graphs.daily_graph import BERTO_EDITORIAL_CHANNEL_ID
    from src.application.services import daily_social_pack, shorts_editorial_gate

    wf = FakeWorkflow(tmp_path, with_source=True)
    wf.store.data["channel_id"] = wf.store.channel_id = BERTO_EDITORIAL_CHANNEL_ID
    import hashlib

    candidates = wf.store.data["candidates"] = {}
    built = []
    monkeypatch.setattr(shorts_editorial_gate, "short_review_reasons", lambda row: [])
    monkeypatch.setattr(
        daily_social_pack,
        "build_social_pack",
        lambda row, _dir: built.append(row["candidate_id"]) or {"mp4": "render.mp4"},
    )

    def prepare(*a, **kw):
        for key in selection:
            if key != "absent":
                media = tmp_path / (key + ".mp4")
                media.write_bytes(key.encode())
                candidates[key] = {
                    "kind": "shorts",
                    "report": {"status": "READY_FOR_REVIEW"},
                    "video_path": str(media),
                    "video_sha256": hashlib.sha256(key.encode()).hexdigest(),
                }
        return {
            "formats": {
                "shorts": {
                    "status": "READY_FOR_REVIEW",
                    "candidates": [
                        {
                            "candidate_id": key,
                            "kind": "shorts",
                            "video_path": str(tmp_path / (key + ".mp4")),
                        }
                        for key in selection
                    ],
                }
            }
        }

    wf.prepare_media = prepare
    result = _run(wf)
    assert built == expected
    assert list(result["social"]["items"]) == expected
    assert result["social"].get("status") == status
    assert result["publish"] is None


def test_berto_social_still_blocks_ready_without_editorial_review(tmp_path, monkeypatch):
    from src.application.graphs.daily_graph import BERTO_EDITORIAL_CHANNEL_ID
    from src.application.services import daily_social_pack

    wf = FakeWorkflow(tmp_path, with_source=True)
    wf.store.data["channel_id"] = wf.store.channel_id = BERTO_EDITORIAL_CHANNEL_ID
    import hashlib

    wf.store.data["candidates"] = {}
    monkeypatch.setattr(
        daily_social_pack,
        "build_social_pack",
        lambda *a: pytest.fail("Short cannot bypass editorial review"),
    )

    def prepare(*a, **kw):
        media = tmp_path / "s0.mp4"
        media.write_bytes(b"test")
        row = {
            "kind": "shorts",
            "report": {"status": "READY_FOR_REVIEW"},
            "video_path": str(media),
            "video_sha256": hashlib.sha256(b"test").hexdigest(),
        }
        wf.store.data["candidates"]["s0"] = row
        return {
            "formats": {
                "shorts": {
                    "status": "READY_FOR_REVIEW",
                    "candidates": [
                        {"candidate_id": "s0", "kind": "shorts", "video_path": str(media)}
                    ],
                }
            }
        }

    wf.prepare_media = prepare
    result = _run(wf)
    assert result["social"]["status"] == "SHORT_EDITORIAL_REVIEW_REQUIRED"
    assert result["social"]["items"] == {}
    assert result["publish"] is None


def test_berto_social_blocks_preledger_short_before_render(tmp_path, monkeypatch):
    from src.application.graphs.daily_graph import BERTO_EDITORIAL_CHANNEL_ID
    from src.application.services import daily_social_pack

    wf = FakeWorkflow(tmp_path, with_source=True)
    wf.store.data["channel_id"] = wf.store.channel_id = BERTO_EDITORIAL_CHANNEL_ID
    monkeypatch.setattr(
        daily_social_pack,
        "build_social_pack",
        lambda *a: pytest.fail("Legacy Short cannot bypass quota"),
    )
    wf.prepare_media = lambda *a, **kw: pytest.fail("Legacy Short must block duplicate selection")
    result = _run(wf)
    assert result["status"] == "FILA_LOCAL_REQUER_RECONCILIACAO"
    assert result["social"]["items"] == {}
    assert result["publish"] is None


@pytest.mark.parametrize(
    "row,verified",
    [
        ({"broadcast_id": "LIVEID12345", "channel_id": "UCx"}, "UCx"),
        ({"broadcast_id": "DIFFERENTID", "channel_id": "UCx"}, False),
        ({"broadcast_id": "LIVEID12345", "channel_id": "UCy"}, False),
        ({"broadcast_id": "LIVEID12345"}, False),
    ],
)
def test_vod_owner_requires_exact_broadcast_and_channel(tmp_path, row, verified):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    wf = FakeWorkflow(tmp_path, with_source=False)
    client = AsyncMock()
    client.get_authenticated_channel.return_value = SimpleNamespace(youtube_channel_id="UCx")
    client.list_live_broadcasts.return_value = [row]
    wf.read_client = AsyncMock(return_value=client)

    def fetch(live_id, session_dir, *, verify_owner, wait_seconds):
        assert verify_owner(live_id) == verified
        return {"path": str(tmp_path / "live.mp4")}

    _run(wf, fetch_vod=fetch, no_publish=True)


@pytest.mark.parametrize("existing", ["fresh", "legacy", "changed"])
def test_priority_vod_graph_persists_only_receipted_source(tmp_path, existing):
    import hashlib
    from contextlib import nullcontext
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from src.application.services.daily_vod import fetch_own_vod

    wf = FakeWorkflow(tmp_path, with_source=False)
    client = AsyncMock()
    client.get_authenticated_channel.return_value = SimpleNamespace(youtube_channel_id="UCx")
    client.list_live_broadcasts.return_value = [
        {"broadcast_id": "LIVEID12345", "channel_id": "UCx"}
    ]
    wf.read_client = AsyncMock(return_value=client)
    wf.store.lock = lambda _sid: nullcontext()
    wf.store.save = lambda state: wf.store.data.update(state)
    original_finish = wf.finish

    def finish(sid, *, sources, live_id):
        result = original_finish(sid, sources=sources, live_id=live_id)
        if sources:
            result["source"]["sha256"] = hashlib.sha256(sources[0].read_bytes()).hexdigest()
            wf.store.data["source"] = result["source"]
        return result

    wf.finish = finish

    class Downloader:
        def download_vod(self, video_id, target, *, min_height):
            target.write_bytes(b"video")

    def fetch(live_id, session_dir, *, verify_owner, wait_seconds):
        return fetch_own_vod(
            live_id,
            session_dir,
            verify_owner=verify_owner,
            downloader=Downloader(),
            disk_usage=lambda _: SimpleNamespace(free=500 * 1024**3),
            probe=lambda _: SimpleNamespace(
                width=1920, height=1080, has_audio=True, duration_seconds=60
            ),
        )

    target = tmp_path / "source" / "live-LIVEID12345.mp4"
    if existing == "legacy":
        target.parent.mkdir()
        target.write_bytes(b"other")
    elif existing == "changed":
        assert fetch("LIVEID12345", tmp_path, verify_owner=lambda _: "UCx", wait_seconds=0)[
            "verified_receipt"
        ]
        target.write_bytes(b"other")
    _run(wf, fetch_vod=fetch, no_publish=True)
    proof = wf.store.data.get("priority_vod_identity")
    if existing == "fresh":
        assert proof == {
            "live_id": "LIVEID12345",
            "channel_id": "UCx",
            "receipt_schema": 1,
            "origin": "own_channel_vod",
            "sha256": hashlib.sha256(b"video").hexdigest(),
        }
    else:
        assert proof is None
        assert target.read_bytes() == b"other"
