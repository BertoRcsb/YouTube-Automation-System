import json
from pathlib import Path

from src.application.services.daily_session_store import DailySessionStore, read_json, write_json
from src.application.services.daily_workflow import DailyWorkflow
from src.application.services.learning.live_preparation import BERTO_CHANNEL, persist_live_learning, research_freshness, reuse_audit_terms


def _package(tmp, channel=BERTO_CHANNEL):
    p = tmp / "package.json"
    write_json(p, {"channel_id": channel, "kind": "live", "session_id": "test",
        "local_date": "2026-12-25", "context": {"game": "Arma Reforger"},
        "metadata": {"title": "Everon", "tags": ["arma reforger"]},
        "research": {"complete": False, "keywords": [
            {"keyword": "arma reforger"}, {"keyword": "unrelated"}],
            "brazilian_references": [{"video_id": "TZb-l6Ha8ZI", "metrics": {"views": 2}}],
            "analytics": {"status": "UNAVAILABLE"}},
        "report": {"packaging_review": {"hook_ok": True}}})
    return p


def test_persistent_evidence_idempotent(tmp_path):
    p = _package(tmp_path)
    base = tmp_path / "learning"
    first = persist_live_learning(package_path=p, base_dir=base)
    assert first == persist_live_learning(package_path=p, base_dir=base)
    record = json.loads(first.read_text())
    assert record["hermes"]["research_complete"] is False
    assert record["hermes"]["brazil"][0]["metrics"]["views"] == 2
    assert record["hermes"]["analytics"] == {"status": "UNAVAILABLE"}
    assert [x["decision"] for x in record["decisions"]["term_decisions"]] == ["ADOPTED", "NOT_ADOPTED"]
    assert record["follow_up"]["ages_days"] == [7, 14, 28]
    assert record["live_delivery_checklist"]["status"] == "RECOMMENDATIONS_NOT_OBSERVATIONS"
    ledger = json.loads((base / "seo_packaging.json").read_text())
    assert len(ledger["prepare:test"]["observations"]) == 1
    assert ledger["prepare:test"]["observations"][0]["value"] is None


def test_unrelated_channel_is_untouched(tmp_path):
    p = _package(tmp_path, "other")
    base = tmp_path / "learning"
    assert persist_live_learning(package_path=p, base_dir=base) is None
    assert not base.exists()


def test_prepare_calls_learning(tmp_path, monkeypatch):
    store = DailySessionStore(tmp_path / "sessions", BERTO_CHANNEL)
    service = DailyWorkflow(store, None, lambda _: None)
    monkeypatch.setattr(service, "_all_prompts", lambda state, **kw: {"live": {}})
    monkeypatch.setattr(service, "_research", lambda state: {"complete": False})
    monkeypatch.setattr(service, "_live_package", lambda state, research: _package(tmp_path))
    result = service.prepare("test", context={"game": "Arma Reforger", "platform": "PS5"}, references=[])
    assert Path(result["learning_path"]).is_file()
    assert result["research_status"] == "INCOMPLETA"
    assert result["learning_research"]["status"] == "MISSING_OR_INCOMPLETE"
    assert result["learning_research"]["warnings"]


def test_research_freshness_distinguishes_stale_and_current():
    assert research_freshness({"complete": True}, "2026-12-25")["status"] == "STALE_OR_UNDATED"
    assert research_freshness({"complete": True, "generated_at": "2026-12-25T01:00:00Z"},
                              "2026-12-25")["status"] == "STALE_OR_UNDATED"
    assert research_freshness({"complete": True, "generated_at": "2026-12-25T15:00:00Z"},
                              "2026-12-25")["status"] == "SAME_DAY_RESEARCH_REPORTED"


def test_audit_terms_are_bounded_and_contextual():
    context = {"game": "Arma Reforger", "platform": "PS5", "mode": "PvE hardcore"}
    result = reuse_audit_terms(context=context, research={"keywords": [{"keyword": "arma reforger"}]},
                               channel_id=BERTO_CHANNEL)
    historical = {row["keyword"]: row for row in result["historical_search_terms"]}
    assert historical["arma reforger ps5"]["historical_search_views"] == 103
    assert historical["arma reforger pve"]["historical_search_views"] == 16
    assert "mention_count" not in historical["arma reforger pve"]
    assert len([row for row in result["keywords"] if row["keyword"] == "arma reforger"]) == 1
    other = reuse_audit_terms(context={**context, "platform": "PC", "mode": "PvP"},
                              research={}, channel_id=BERTO_CHANNEL)
    assert all("ps5" not in row["keyword"] and "pve" not in row["keyword"]
               for row in other["historical_search_terms"])
    assert reuse_audit_terms(context={**context, "game": "Gran Turismo"}, research={},
                             channel_id=BERTO_CHANNEL) == {}


def test_cache_checks_actual_brt_day_channel_and_context():
    from datetime import datetime, timezone
    from src.application.services.learning.live_preparation import cache_rejection, research_scope
    state = {"channel_id": BERTO_CHANNEL, "date": "2026-12-24",
             "context": {"game": "Arma Reforger", "platform": "PS5", "mode": "PvE"}}
    cached = {"channel_id": BERTO_CHANNEL, "complete": True,
              "game": "Arma Reforger", "platform": "PS5",
              "research_scope": research_scope(state["context"]),
              "generated_at": "2026-12-25T02:59:00Z"}
    now = datetime(2026, 12, 25, 3, 1, tzinfo=timezone.utc)
    assert cache_rejection(cached, state, now=now) == "STALE_OR_UNDATED"
    cached["generated_at"] = "2026-12-25T03:00:00Z"
    assert cache_rejection(cached, state, now=now) is None
    state["context"]["mode"] = "PvP"
    assert cache_rejection(cached, state, now=now) == "CONTEXT_MISMATCH_OR_UNVERIFIED"


def test_final_package_rebuild_records_exact_file_hash(tmp_path):
    import hashlib
    store = DailySessionStore(tmp_path / "sessions", BERTO_CHANNEL)
    session = store.prepare_id("learning-rebuild", game="Arma Reforger", platform="PS5")
    state = store.load(session)
    state["context"].update(game="Arma Reforger", platform="PS5", mode="PvE hardcore")
    service = DailyWorkflow(store, None, lambda _: None)
    first = service._live_package(state, {"complete": False})
    state["context"]["map"] = "Everon"
    second = service._live_package(state, {"complete": False})
    assert first != second
    for package in (first, second):
        digest = hashlib.sha256(package.read_bytes()).hexdigest()
        record = read_json(tmp_path / "learning" / "live_preparation" / state["date"] / f"{digest}.json")
        assert record["package_sha256"] == digest
    assert state["live_package"] == str(second)


def test_bertos_live_tags_filter_unrelated_and_unconfirmed():
    from src.application.services.daily_research import build_live_metadata
    result = build_live_metadata(
        context={"game": "Arma Reforger", "platform": "PS5", "mode": "PvE hardcore",
                 "channel_id": BERTO_CHANNEL, "map": "Everon"},
        research={"keywords": [{"keyword": x} for x in (
            "arma 3", "squad", "arma 4", "arma reforger pvp", "arma reforger xbox", "arma reforger pc",
        )]},
    )
    tags = " ".join(result["tags"]).casefold()
    assert all(x not in tags for x in ("arma 3", "squad", "arma 4", "pvp", "xbox", " pc"))
    assert "arma reforger pve" in tags and "milsim" in tags
    assert all(x not in result["hashtags"] for x in ("#arma3", "#squad", "#arma4"))
    assert result["tag_rejections"]["arma reforger pvp"] == "UNCONFIRMED_MODE"
