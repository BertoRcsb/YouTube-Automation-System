import hashlib
import json
from datetime import UTC
from pathlib import Path

from src.application.services.daily_session_store import DailySessionStore, read_json, write_json
from src.application.services.daily_workflow import DailyWorkflow
from src.application.services.learning.live_preparation import (
    BERTO_CHANNEL,
    EVIDENCE_ROOT,
    _allowed_audit_terms,
    persist_live_learning,
    research_freshness,
    reuse_audit_terms,
)


def _package(tmp, channel=BERTO_CHANNEL):
    p = tmp / "package.json"
    write_json(
        p,
        {
            "channel_id": channel,
            "kind": "live",
            "session_id": "test",
            "local_date": "2026-12-25",
            "context": {"game": "Arma Reforger"},
            "metadata": {"title": "Everon", "tags": ["arma reforger"]},
            "research": {
                "complete": False,
                "keywords": [{"keyword": "arma reforger"}, {"keyword": "unrelated"}],
                "brazilian_references": [{"video_id": "TZb-l6Ha8ZI", "metrics": {"views": 2}}],
                "analytics": {"status": "UNAVAILABLE"},
            },
            "report": {"packaging_review": {"hook_ok": True}},
        },
    )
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
    assert [x["decision"] for x in record["decisions"]["term_decisions"]] == [
        "ADOPTED",
        "NOT_ADOPTED",
    ]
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
    result = service.prepare(
        "test", context={"game": "Arma Reforger", "platform": "PS5"}, references=[]
    )
    assert Path(result["learning_path"]).is_file()
    assert result["research_status"] == "INCOMPLETA"
    assert result["learning_research"]["status"] == "MISSING_OR_INCOMPLETE"
    assert result["learning_research"]["warnings"]


def test_research_freshness_distinguishes_stale_and_current():
    assert research_freshness({"complete": True}, "2026-12-25")["status"] == "STALE_OR_UNDATED"
    assert (
        research_freshness(
            {"complete": True, "generated_at": "2026-12-25T01:00:00Z"}, "2026-12-25"
        )["status"]
        == "STALE_OR_UNDATED"
    )
    assert (
        research_freshness(
            {"complete": True, "generated_at": "2026-12-25T15:00:00Z"}, "2026-12-25"
        )["status"]
        == "SAME_DAY_RESEARCH_REPORTED"
    )


def test_audit_terms_are_bounded_and_contextual():
    context = {"game": "Arma Reforger", "platform": "PS5", "mode": "PvE hardcore"}
    allowed = _allowed_audit_terms(context)
    assert {"arma reforger", "arma reforger ps5", "arma reforger pve"} <= allowed
    assert len(allowed) <= 9
    other_context = {**context, "platform": "PC", "mode": "PvP"}
    assert "arma reforger" in _allowed_audit_terms(other_context)
    assert all(
        "ps5" not in term and "pve" not in term for term in _allowed_audit_terms(other_context)
    )
    assert "arma reforger servidor br" not in allowed
    assert "arma reforger servidor br" in _allowed_audit_terms(
        {**context, "server": "[BR] J4CKASS"}
    )
    assert (
        reuse_audit_terms(
            context={**context, "game": "Gran Turismo"}, research={}, channel_id=BERTO_CHANNEL
        )
        == {}
    )
    assert reuse_audit_terms(context=context, research={}, channel_id="other") == {}


def test_audit_terms_without_private_source_preserve_existing_research(tmp_path):
    research = {"keywords": [{"keyword": "arma reforger"}], "complete": False}
    context = {"game": "Arma Reforger", "platform": "PS5", "mode": "PvE hardcore"}
    assert (
        reuse_audit_terms(
            context=context, research=research, channel_id=BERTO_CHANNEL, evidence_root=tmp_path
        )
        == research
    )
    assert not list(tmp_path.iterdir())


def test_audit_terms_with_authorized_local_source():
    import os
    import re

    import pytest

    if os.environ.get("DAILY_LOCAL_AUDIT_TEST") != "1":
        pytest.skip("Private editorial audit requires local opt-in")
    audit_path = EVIDENCE_ROOT / "audit30d.md"
    assert (
        audit_path.is_file()
        and not audit_path.is_symlink()
        and audit_path.stat().st_size <= 2_000_000
    )
    context = {"game": "Arma Reforger", "platform": "PS5", "mode": "PvE hardcore"}
    research = {"keywords": [{"keyword": "arma reforger"}], "complete": False}
    result = reuse_audit_terms(context=context, research=research, channel_id=BERTO_CHANNEL)
    historical = {row["keyword"]: row for row in result["historical_search_terms"]}
    assert {"arma reforger ps5", "arma reforger pve"} <= historical.keys()
    assert historical.keys() <= _allowed_audit_terms(context)
    assert result["complete"] is False
    digest = hashlib.sha256(audit_path.read_bytes()).hexdigest()
    section = (
        audit_path.read_text(encoding="utf-8")
        .split("## Termos encontrados nas buscas reais", maxsplit=1)[1]
        .split("##", maxsplit=1)[0]
    )
    for row in historical.values():
        assert row["source"] == "OWN_SEARCH_AUDIT_HISTORICAL"
        assert type(row["historical_search_views"]) is int
        measured = re.search(rf"\b{re.escape(row['keyword'])}\s+(\d+)\b", section)
        assert measured is not None
        assert row["historical_search_views"] == int(measured.group(1))
        assert "mention_count" not in row
        assert row["evidence_sha256"] == digest
    assert len([row for row in result["keywords"] if row["keyword"] == "arma reforger"]) == 1
    other = reuse_audit_terms(
        context={**context, "platform": "PC", "mode": "PvP"}, research={}, channel_id=BERTO_CHANNEL
    )
    assert all(
        "ps5" not in row["keyword"] and "pve" not in row["keyword"]
        for row in other["historical_search_terms"]
    )


def test_cache_checks_actual_brt_day_channel_and_context():
    from datetime import datetime

    from src.application.services.learning.live_preparation import cache_rejection, research_scope

    state = {
        "channel_id": BERTO_CHANNEL,
        "date": "2026-12-24",
        "context": {"game": "Arma Reforger", "platform": "PS5", "mode": "PvE"},
    }
    cached = {
        "channel_id": BERTO_CHANNEL,
        "complete": True,
        "game": "Arma Reforger",
        "platform": "PS5",
        "research_scope": research_scope(state["context"]),
        "generated_at": "2026-12-25T02:59:00Z",
    }
    now = datetime(2026, 12, 25, 3, 1, tzinfo=UTC)
    assert cache_rejection(cached, state, now=now) == "STALE_OR_UNDATED"
    cached["generated_at"] = "2026-12-25T03:00:00Z"
    assert cache_rejection(cached, state, now=now) is None
    state["context"]["mode"] = "PvP"
    assert cache_rejection(cached, state, now=now) == "CONTEXT_MISMATCH_OR_UNVERIFIED"


def test_final_package_rebuild_records_exact_file_hash(tmp_path):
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
        record = read_json(
            tmp_path / "learning" / "live_preparation" / state["date"] / f"{digest}.json"
        )
        assert record["package_sha256"] == digest
    assert state["live_package"] == str(second)


def test_bertos_live_tags_restore_curated_affinity_without_false_claims():
    from src.application.services.daily_research import build_live_metadata

    result = build_live_metadata(
        context={
            "game": "Arma Reforger",
            "platform": "PS5",
            "mode": "PvE hardcore",
            "channel_id": BERTO_CHANNEL,
            "map": "Everon",
        },
        research={
            "keywords": [
                {"keyword": x}
                for x in (
                    "arma 3",
                    "squad",
                    "arma 4",
                    "arma reforger pvp",
                    "arma reforger xbox",
                    "arma reforger pc",
                    "arma reforger pvpve",
                    "squad ps5 gameplay",
                )
            ]
        },
    )
    tags = " ".join(result["tags"]).casefold()
    from src.application.services.shorts_metadata_generator import tag_list_cost

    assert all(x not in tags for x in ("pvpve", "xbox", " pc"))
    assert all(
        x in result["tags"]
        for x in (
            "arma reforger pve",
            "arma reforger pvp",
            "arma 3",
            "arma 4",
            "squad",
            "hell let loose",
            "ready or not",
            "escape from tarkov",
            "gray zone warfare",
            "milsim",
            "jogos de tiro",
            "games",
            "gaming",
            "geek",
        )
    )
    assert all(x not in result["hashtags"] for x in ("#arma3", "#squad", "#arma4"))
    assert len(result["hashtags"]) <= 15
    assert all(tag == tag.lower() for tag in result["hashtags"])
    assert result["tag_rejections"]["arma reforger xbox"] == "UNCONFIRMED_PLATFORM"
    assert result["tag_rejections"]["arma reforger pvpve"] == "UNCONFIRMED_MODE"
    assert result["tag_rejections"]["squad ps5 gameplay"] == "UNRELATED_GAME"
    assert len(result["tags"]) >= 30
    assert 490 <= tag_list_cost(result["tags"]) <= 500
    assert all(tag == tag.lower() for tag in result["tags"])
    assert "referências de público, não os jogos desta transmissão" in result["description"]
    assert "Modo confirmado: PvE hardcore" in result["description"]
    assert len(result["title"].encode()) <= 100
    assert len(result["description"].encode()) <= 5000


def test_bertos_live_confirmed_title_campaign_is_reserved():
    from src.application.services.daily_research import build_live_metadata
    from src.application.services.shorts_metadata_generator import tag_list_cost

    result = build_live_metadata(
        context={
            "game": "Arma Reforger",
            "platform": "PS5",
            "mode": "PvE",
            "channel_id": BERTO_CHANNEL,
            "map": "Everon",
            "campaign": "Operacao Horizonte",
            "title": "Operacao Horizonte em Everon | Arma Reforger PS5",
        },
        research={},
    )
    assert "operacao horizonte" in result["tags"]
    assert "Campanha desta sessão: Operacao Horizonte" in result["description"]
    assert result["term_coverage"]["ok"]
    assert "Arma Reforger no PS5" in result["description"]
    assert "ao vivo no pc" not in result["description"].lower()
    assert tag_list_cost(result["tags"]) <= 500
    assert "squad" in result["tags"]
    assert "#squad" not in result["hashtags"]


def test_last_four_actual_lives_from_dated_inventory(tmp_path):
    from src.application.services.learning.live_preparation import recent_live_comparison

    # Synthetic rows exercise the real CSV reader, not a private local inventory.
    inventory = tmp_path / "inventario30d.csv"
    inventory.write_text(
        "id,titulo,publicado_utc,privacidade,tipo_analytics\n"
        "fixture0001,Arma Reforger A,2026-12-20T12:00:00Z,public,live_data_api\n"
        "fixture0005,Arma Reforger E,2026-12-24T12:00:00Z,public,liveStream\n"
        "fixture0002,Arma Reforger B,2026-12-21T12:00:00Z,public,liveStream\n"
        "fixture0004,Arma Reforger D,2026-12-23T12:00:00Z,public,live_data_api\n"
        "fixture0003,Arma Reforger C,2026-12-22T12:00:00Z,public,live_data_api\n"
        "fixture0005,Arma Reforger E,2026-12-24T12:00:00Z,public,liveStream\n"
        "fixture0006,Arma Reforger #shorts,2026-12-25T12:00:00Z,public,liveStream\n"
        "fixture0007,Arma Reforger private,2026-12-25T12:00:00Z,private,liveStream\n"
        "fixture0008,Arma Reforger upload,2026-12-25T12:00:00Z,public,video\n"
        "fixture0009,Arma Reforger future,9999-01-01T12:00:00Z,public,liveStream\n",
        encoding="utf-8",
    )
    comparison = recent_live_comparison({"complete": True}, evidence_root=tmp_path)
    assert comparison["status"] == "HISTORICAL_OR_INCOMPLETE"
    assert comparison["count"] == 4
    assert [row["video_id"] for row in comparison["references"]] == [
        "fixture0005",
        "fixture0004",
        "fixture0003",
        "fixture0002",
    ]
    assert comparison["historical_evidence"]["observed_date"] == "2026-12-25"
    assert (
        comparison["historical_evidence"]["sha256"]
        == hashlib.sha256(inventory.read_bytes()).hexdigest()
    )
    assert all(
        row["source"] == "HISTORICAL_INVENTORY_2026-12-25" for row in comparison["references"]
    )


def test_last_four_without_local_inventory_is_honest(tmp_path):
    from src.application.services.learning.live_preparation import recent_live_comparison

    comparison = recent_live_comparison({"complete": True}, evidence_root=tmp_path)
    assert comparison["status"] == "HISTORICAL_OR_INCOMPLETE"
    assert comparison["count"] == 0
    assert comparison["references"] == []
    assert comparison["historical_evidence"] == {
        "source": "inventario30d.csv",
        "status": "UNAVAILABLE",
    }


def test_last_four_current_owner_history_without_inventory(tmp_path):
    from src.application.services.learning.live_preparation import recent_live_comparison

    rows = [
        {
            "video_id": f"fixture{i:04d}",
            "title": "Arma Reforger live",
            "published_at": f"2026-12-{20 + i}T12:00:00Z",
            "privacy_status": "public",
            "channel_id": BERTO_CHANNEL,
            "format_evidence": {"basis": "YOUTUBE_LIVE_STREAMING_DETAILS", "format": "live"},
            "live_broadcast_content": "none",
            "live_actual_start": f"2026-12-{20 + i}T12:00:00Z",
            "live_actual_end": f"2026-12-{20 + i}T14:00:00Z",
        }
        for i in range(1, 5)
    ]
    rows.extend(
        [
            {**rows[0], "video_id": "fixture0005", "channel_id": "other"},
            {**rows[0], "video_id": "fixture0006", "live_broadcast_content": "upcoming"},
            {**rows[0], "video_id": "fixture0007", "format_evidence": {"format": "live"}},
        ]
    )
    research = {"channel_id": BERTO_CHANNEL, "complete": True, "own_history": rows}
    result = recent_live_comparison(research, evidence_root=tmp_path)
    assert result["status"] == "CURRENT_CHANNEL_HISTORY"
    assert [row["video_id"] for row in result["references"]] == [
        "fixture0004",
        "fixture0003",
        "fixture0002",
        "fixture0001",
    ]
    assert all(row["source"] == "CHANNEL_HISTORY_LIVE" for row in result["references"])
    assert result["historical_evidence"]["status"] == "UNAVAILABLE"
    assert (
        recent_live_comparison({**research, "complete": False}, evidence_root=tmp_path)["status"]
        == "HISTORICAL_OR_INCOMPLETE"
    )


def test_sparse_reference_live_has_question_not_guessed_map():
    from src.application.services.daily_research import build_live_metadata

    result = build_live_metadata(
        context={
            "game": "Arma Reforger",
            "platform": "PS5",
            "mode": "PvE hardcore",
            "channel_id": BERTO_CHANNEL,
            "hook": "PvE hardcore com o J4CKASS",
        },
        research={},
    )
    assert result["title_source"] == "editorial_question"
    assert "?" in result["title"] and "PvE" in result["title"]
    assert "Everon" not in result["title"] and "Anizay" not in result["title"]
    assert result["live_title_comparison"]["status"] == "HISTORICAL_OR_INCOMPLETE"
    assert "https://discord.gg/MaEzQTxwMm" in result["description"]
    assert not result["description"].startswith("Ao vivo no PC")


def test_preparation_receipt_rechecks_real_art_after_attachment(tmp_path):
    from PIL import Image

    store = DailySessionStore(tmp_path / "sessions", BERTO_CHANNEL)
    sid = store.prepare_id("live-quality", game="Arma Reforger", platform="PS5")
    state = store.load(sid)
    state["context"].update(game="Arma Reforger", platform="PS5", mode="PvE")
    store.save(state)
    service = DailyWorkflow(store, None, lambda _: None)
    package = service._live_package(state, {"complete": False})
    before = read_json(package)["report"]
    assert before["preparation_status"] == "INCOMPLETA"
    assert before["thumbnail_verified"] is False
    path = tmp_path / "owner-review-fixture.jpg"
    Image.new("RGB", (1280, 720), "navy").save(path)
    art = service.attach_art(sid, path=path, kind="live", candidate_id=None, owner_confirmed=True)
    assert art["art"]["valid"] and art["art"]["attested"]
    final_path = Path(store.load(sid)["live_package"])
    full = read_json(final_path)
    final = full["report"]
    assert art["package"] == str(final_path)
    assert art["preview"] == full["metadata"]
    for key in ("preparation_status", "preparation_reasons", "thumbnail_verified"):
        assert art[key] == final[key]
    digest = hashlib.sha256(final_path.read_bytes()).hexdigest()
    receipt = read_json(
        tmp_path / "learning" / "live_preparation" / state["date"] / f"{digest}.json"
    )
    assert receipt["package_sha256"] == digest
    assert receipt["hermes"]["live_title_comparison"] == full["metadata"]["live_title_comparison"]
    for key in ("preparation_status", "preparation_reasons", "thumbnail_verified"):
        assert receipt["cerebro"][key] == final[key]
    invalid = tmp_path / "invalid.jpg"
    invalid.write_bytes(b"not an image")
    refused = service.attach_art(
        sid, path=invalid, kind="live", candidate_id=None, owner_confirmed=True
    )
    assert refused["art"]["valid"] is False
    assert (
        "package" not in refused
        and "thumbnail_verified" not in refused
        and "preview" not in refused
    )
    assert store.load(sid)["live_package"] == str(final_path)
    assert final["thumbnail_verified"] is True
    assert final["preparation_status"] == "INCOMPLETA"  # research not magically complete
    assert not any("capa atual" in r for r in final["preparation_reasons"])
