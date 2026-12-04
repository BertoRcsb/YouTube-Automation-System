from datetime import UTC, datetime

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
        self.data = {"channel_id": "UCx", "date": "2099-01-01", "candidates": candidates}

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
            youtube_channel_id="UCx", uploads_playlist_id="uploads")
        client.list_channel_videos.return_value = ([], 1)
        client.enrich_video_metadata.return_value = {}
        return client

    def finish(self, sid, *, sources, live_id):
        self.calls.append(("finish", [str(s) for s in sources]))
        if sources:
            self.source = {"path": str(sources[0])}
        return {"session_id": sid, "live_id": live_id or "LIVEID12345", "source": self.source}

    def prepare_media(self, sid, *, kinds, sources, required_studio):
        self.calls.append(("media", tuple(kinds)))
        return {"formats": {k: {"status": "READY_FOR_REVIEW"} for k in kinds}}

    def publish(self, sid, **kw):
        self.calls.append(("publish",))
        self.published = kw
        return {"status": "LOTE_PROCESSADO"}


def _run(wf, **kw):
    kw.setdefault("no_publish", False)
    return run_post_live(
        wf, session_id="S", live_id="LIVEID12345", sources=[], wait_seconds=0,
        publication_factory=lambda: object(), schedule=SCHEDULE, **kw,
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
            return {"results": {"s0": {"status": "PENDENTE"}, "s1": {"status": "SCHEDULED"},
                                "c": {"status": "FAILED_BLOCKING"}}}
        return {"results": {kw["candidate_id"]: {"status": "SCHEDULED", "video_id": "AAAAAAAAAAA"}}}

    wf.publish = publish
    out = publish_in_slots(wf, "S", object(), kinds=(), wait_seconds=0, schedule=SCHEDULE, resume_delay=0)
    assert calls == [None, "s0"]
    assert out["publish"]["results"]["s0"]["status"] == "SCHEDULED"
    assert out["publish"]["results"]["c"]["status"] == "FAILED_BLOCKING"
