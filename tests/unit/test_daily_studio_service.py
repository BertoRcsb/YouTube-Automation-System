from __future__ import annotations

import hashlib
import tempfile
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path

from src.application.services.daily_studio import (
    plan_daily_studio,
    related_video_tasks,
    run_daily_studio,
    studio_capability_checklist,
)

VIDEO = "abcdefghijk"
LIVE = "lmnopqrstuv"


class _Adapter:
    allowed = True
    verified = True
    verification_evidence = {"source": "unit-test-fixture", "selector_contract": "fixture-only"}
    authenticated_browser_authorized = True
    allowed_operations = {"related_video", "card", "end_screen", "pinned_comment", "cover", "trim"}
    verified_operations = allowed_operations

    def __init__(self, *, readback=True, eligibility=None):
        self.readback_result = readback
        self.eligibility = eligibility or {"channel_id": "UC_owner", "privacy": "unlisted"}
        self.calls = []

    def check_target(self, channel_id, video_id):
        self.calls.append(("target", channel_id, video_id))
        return True

    def verify_related_video_eligibility(self, candidate_id, channel_id):
        self.calls.append(("eligibility", candidate_id, channel_id))
        return self.eligibility

    def verify_existing_comment(self, comment_id, channel_id, video_id):
        self.calls.append(("comment", comment_id, channel_id, video_id))
        return {
            "comment_id": comment_id,
            "channel_id": channel_id,
            "video_id": video_id,
            "exists": True,
        }

    def execute(self, operation, channel_id, video_id):
        self.calls.append(("execute", operation["operation"], channel_id, video_id))
        return {"saved": True}

    def readback(self, operation, result, channel_id, video_id):
        self.calls.append(("readback", operation["operation"], channel_id, video_id))
        return self.readback_result


def test_short_default_related_video_is_optional_and_marks_eligibility_preconditions():
    plan = plan_daily_studio(kind="short", live_id=LIVE)

    assert plan == [
        {
            "operation": "related_video",
            "required": False,
            "status": "PENDING",
            "target": {"channel_id": None, "video_id": None},
            "payload": {"related_video_id": LIVE},
            "reason": "No verified and explicitly allowed Studio adapter was supplied.",
            "preconditions": [
                "candidate ownership must match the target channel",
                "candidate privacy must be public or unlisted",
            ],
        }
    ]


def test_requested_optional_operations_are_planned_without_blocking():
    plan = plan_daily_studio(kind="video", live_id=None, required=("card", "cover"))

    assert [(item["operation"], item["required"], item["status"]) for item in plan] == [
        ("end_screen", False, "PENDING"),
        ("card", True, "PENDING"),
        ("cover", True, "PENDING"),
    ]
    assert [item["operation"] for item in plan_daily_studio(kind="video", live_id=None)] == [
        "end_screen"
    ]


def test_unknown_operation_is_rejected():
    try:
        plan_daily_studio(kind="video", live_id=None, required=("guess_selector",))
    except ValueError as exc:
        assert "unsupported Studio operation" in str(exc)
    else:
        raise AssertionError("unknown operation must fail")


def test_no_adapter_stays_pending_and_does_not_mutate_input():
    plan = plan_daily_studio(
        kind="cuts", live_id=LIVE, required=("card",), artifacts={"rendered_duration_seconds": 40}
    )
    result = run_daily_studio(plan, channel_id="UC_owner", video_id=VIDEO)

    assert result[0]["status"] == "PENDING"
    assert result[0]["target"] == {"channel_id": "UC_owner", "video_id": VIDEO}
    assert plan[0]["target"] == {"channel_id": None, "video_id": None}


def test_verified_adapter_checks_target_executes_and_requires_readback():
    adapter = _Adapter()
    plan = plan_daily_studio(kind="short", live_id=LIVE)

    result = run_daily_studio(plan, channel_id="UC_owner", video_id=VIDEO, surface=adapter)

    assert result[0]["status"] == "VERIFIED"
    assert [call[0] for call in adapter.calls] == ["target", "eligibility", "execute", "readback"]


def test_related_video_wrong_channel_or_private_candidate_is_blocked():
    adapter = _Adapter(eligibility={"channel_id": "UC_other", "privacy": "public"})
    plan = plan_daily_studio(kind="short", live_id=LIVE)

    result = run_daily_studio(plan, channel_id="UC_owner", video_id=VIDEO, surface=adapter)

    assert result[0]["status"] == "BLOCKED"
    assert not any(call[0] == "execute" for call in adapter.calls)


def test_unverified_or_unauthorized_adapter_cannot_execute():
    adapter = _Adapter()
    adapter.authenticated_browser_authorized = False
    plan = plan_daily_studio(
        kind="cuts", live_id=LIVE, required=("card",), artifacts={"card_time_seconds": 10}
    )

    result = run_daily_studio(plan, channel_id="UC_owner", video_id=VIDEO, surface=adapter)

    assert result[0]["status"] == "PENDING"
    assert adapter.calls == []


def test_readback_failure_is_not_reported_as_success():
    adapter = _Adapter(readback=False)
    plan = plan_daily_studio(
        kind="video",
        live_id=None,
        required=("end_screen",),
        artifacts={"rendered_duration_seconds": 100},
    )
    plan[0]["payload"]["target_video_id"] = LIVE

    result = run_daily_studio(plan, channel_id="UC_owner", video_id=VIDEO, surface=adapter)

    assert result[0]["status"] == "FAILED"
    assert result[0]["reason"] == "Studio readback did not verify the requested state."


def test_existing_exact_comment_id_required_for_pin():
    adapter = _Adapter()
    plan = plan_daily_studio(kind="video", live_id=None, required=("pinned_comment",))

    result = run_daily_studio(plan, channel_id="UC_owner", video_id=VIDEO, surface=adapter)

    pin = next(item for item in result if item["operation"] == "pinned_comment")
    assert pin["status"] == "BLOCKED"
    assert "existing comment_id" in pin["reason"]
    assert not any(call[0] == "execute" for call in adapter.calls)


def test_pin_uses_and_verifies_only_the_supplied_comment_id():
    adapter = _Adapter()
    plan = plan_daily_studio(
        kind="video", live_id=None, artifacts={"comment_id": "comment-exact-123"}
    )

    result = run_daily_studio(plan, channel_id="UC_owner", video_id=VIDEO, surface=adapter)
    pin = next(item for item in result if item["operation"] == "pinned_comment")

    assert pin["status"] == "VERIFIED"
    assert pin["payload"]["comment_id"] == "comment-exact-123"
    assert ("comment", "comment-exact-123", "UC_owner", VIDEO) in adapter.calls
    assert ("execute", "pinned_comment", "UC_owner", VIDEO) in adapter.calls


def test_pin_is_blocked_when_exact_comment_id_is_not_on_target_video():
    class _WrongCommentAdapter(_Adapter):
        def verify_existing_comment(self, comment_id, channel_id, video_id):
            return {
                "comment_id": comment_id,
                "channel_id": channel_id,
                "video_id": "wrong-video",
                "exists": True,
            }

    adapter = _WrongCommentAdapter()
    plan = plan_daily_studio(
        kind="video", live_id=None, artifacts={"comment_id": "comment-exact-123"}
    )
    result = run_daily_studio(plan, channel_id="UC_owner", video_id=VIDEO, surface=adapter)
    pin = next(item for item in result if item["operation"] == "pinned_comment")

    assert pin["status"] == "BLOCKED"
    assert not any(call[0] == "execute" for call in adapter.calls)


def test_trim_requires_preview_and_exact_confirmation():
    adapter = _Adapter()
    adapter.preview_trim = lambda channel, video, start, end: True
    plan = plan_daily_studio(
        kind="video",
        live_id=None,
        required=("trim",),
        artifacts={
            "trim_start_seconds": 12,
            "trim_end_seconds": 25,
        },
    )
    trim = next(item for item in plan if item["operation"] == "trim")
    trim["human_confirmation"] = f"CONFIRM_TRIM {VIDEO} 00:00:12.000 00:00:25.000"

    result = run_daily_studio(plan, channel_id="UC_owner", video_id=VIDEO, surface=adapter)

    assert next(item for item in result if item["operation"] == "trim")["status"] == "VERIFIED"


def test_cuts_and_gameplay_offer_card_only_with_live_target_and_use_supplied_timing():
    for kind in ("cuts", "gameplay"):
        plan = plan_daily_studio(kind=kind, live_id=LIVE, artifacts={"card_time_seconds": 31.25})
        card = next(item for item in plan if item["operation"] == "card")
        assert card["required"] is False
        assert card["payload"] == {
            "target_video_id": LIVE,
            "display_time_seconds": 31.25,
            "display_timecode": "00:00:31.250",
        }
        assert card["time_source"] == "explicit"


def test_card_time_can_be_derived_only_from_probed_render_duration():
    plan = plan_daily_studio(
        kind="cuts", live_id=LIVE, artifacts={"rendered_duration_seconds": 80.0}
    )
    card = next(item for item in plan if item["operation"] == "card")

    assert card["payload"]["display_time_seconds"] == 60.0
    assert card["payload"]["display_timecode"] == "00:01:00.000"
    assert card["time_source"] == "probed_rendered_duration_75_percent"


def test_end_screen_uses_explicit_or_probed_duration_timecodes():
    plan = plan_daily_studio(
        kind="video",
        live_id=None,
        artifacts={"rendered_duration_seconds": 100, "end_screen_target_video_id": LIVE},
    )
    end_screen = next(item for item in plan if item["operation"] == "end_screen")

    assert end_screen["payload"]["start_timecode"] == "00:01:20.000"
    assert end_screen["payload"]["end_timecode"] == "00:01:40.000"
    assert end_screen["time_source"] == "probed_rendered_duration_final_20_seconds"


def test_card_without_time_evidence_stays_pending_and_does_not_execute():
    adapter = _Adapter()
    plan = plan_daily_studio(kind="gameplay", live_id=LIVE)

    result = run_daily_studio(plan, channel_id="UC_owner", video_id=VIDEO, surface=adapter)

    card = next(item for item in result if item["operation"] == "card")
    assert card["status"] == "PENDING"
    assert not any(call[:2] == ("execute", "card") for call in adapter.calls)


def test_short_cover_is_optional_only_when_art_path_is_attached():
    plan = plan_daily_studio(
        kind="short",
        live_id=LIVE,
        artifacts={"cover_path": "/tmp/short-cover.jpg", "cover_sha256": "a" * 64},
    )
    cover = next(item for item in plan if item["operation"] == "cover")

    assert cover["required"] is False
    assert cover["payload"] == {"art_path": "/tmp/short-cover.jpg", "expected_sha256": "a" * 64}


def test_artifact_operations_are_optional_by_default_and_required_by_flag():
    artifacts = {
        "cover_path": "/tmp/cover.jpg",
        "cover_sha256": "b" * 64,
        "comment_id": "selected-comment",
    }
    optional = plan_daily_studio(kind="gameplay", live_id=None, artifacts=artifacts)
    required = plan_daily_studio(
        kind="gameplay",
        live_id=None,
        artifacts=artifacts,
        required=("cover", "pinned_comment"),
    )

    assert {item["operation"]: item["required"] for item in optional} == {
        "cover": False,
        "pinned_comment": False,
        "end_screen": False,
    }
    assert {item["operation"]: item["required"] for item in required} == {
        "cover": True,
        "pinned_comment": True,
        "end_screen": False,
    }


def test_cover_hash_is_rechecked_immediately_before_write():
    with tempfile.TemporaryDirectory() as directory:
        art = Path(directory) / "cover.jpg"
        art.write_bytes(b"reviewed cover")
        expected_hash = hashlib.sha256(art.read_bytes()).hexdigest()
        plan = plan_daily_studio(
            kind="short",
            live_id=LIVE,
            artifacts={"cover_path": str(art), "cover_sha256": expected_hash},
        )
        adapter = _Adapter()

        # Mutation after planning must prevent the adapter write.
        art.write_bytes(b"changed cover")
        result = run_daily_studio(plan, channel_id="UC_owner", video_id=VIDEO, surface=adapter)

        cover = next(item for item in result if item["operation"] == "cover")
        assert cover["status"] == "BLOCKED"
        assert "SHA-256 changed" in cover["reason"]
        assert not any(call[:2] == ("execute", "cover") for call in adapter.calls)


def test_cover_with_matching_hash_reaches_adapter():
    with tempfile.TemporaryDirectory() as directory:
        art = Path(directory) / "cover.jpg"
        art.write_bytes(b"reviewed cover")
        expected_hash = hashlib.sha256(art.read_bytes()).hexdigest()
        plan = plan_daily_studio(
            kind="short",
            live_id=LIVE,
            artifacts={"cover_path": str(art), "cover_sha256": expected_hash},
        )
        adapter = _Adapter()

        result = run_daily_studio(plan, channel_id="UC_owner", video_id=VIDEO, surface=adapter)
        cover = next(item for item in result if item["operation"] == "cover")

        assert cover["status"] == "VERIFIED"
        assert ("execute", "cover", "UC_owner", VIDEO) in adapter.calls


def test_trim_plan_emits_exact_proposal_timecodes_without_applying():
    plan = plan_daily_studio(
        kind="cuts",
        live_id=None,
        required=("trim",),
        artifacts={
            "trim_start_seconds": 65.125,
            "trim_end_seconds": 92.5,
        },
    )
    trim = next(item for item in plan if item["operation"] == "trim")

    assert trim["trim_proposal"] == {
        "start_timecode": "00:01:05.125",
        "end_timecode": "00:01:32.500",
        "status": "PROPOSAL_ONLY",
    }
    assert trim["status"] == "PENDING"


def test_optional_failure_does_not_stop_required_sibling():
    class _PartialAdapter(_Adapter):
        def execute(self, operation, channel_id, video_id):
            if operation["operation"] == "cover":
                raise RuntimeError("cover unavailable")
            return super().execute(operation, channel_id, video_id)

    adapter = _PartialAdapter(eligibility={"channel_id": "UC_owner", "privacy": "public"})
    with tempfile.TemporaryDirectory() as directory:
        art = Path(directory) / "cover.jpg"
        art.write_bytes(b"cover")
        expected_hash = hashlib.sha256(art.read_bytes()).hexdigest()
        plan = plan_daily_studio(
            kind="cuts",
            live_id=LIVE,
            required=("card",),
            artifacts={
                "card_time_seconds": 10,
                "cover_path": str(art),
                "cover_sha256": expected_hash,
            },
        )

        result = run_daily_studio(plan, channel_id="UC_owner", video_id=VIDEO, surface=adapter)

    assert {item["operation"]: item["status"] for item in result} == {
        "card": "VERIFIED",
        "end_screen": "PENDING",
        "cover": "FAILED",
    }


def test_unlisted_video_card_and_short_end_screen_stay_pending():
    adapter = _Adapter()
    plan = plan_daily_studio(
        kind="cuts",
        live_id=LIVE,
        artifacts={
            "rendered_duration_seconds": 24,
            "end_screen_target_video_id": LIVE,
        },
    )
    result = run_daily_studio(plan, channel_id="UC_owner", video_id=VIDEO, surface=adapter)

    assert {item["operation"]: item["status"] for item in result} == {
        "card": "PENDING",
        "end_screen": "PENDING",
    }
    assert all(item["studio_url"].endswith(f"/{VIDEO}/editor") for item in result)
    assert not any(call[0] == "execute" for call in adapter.calls)


def test_invalid_target_video_id_is_rejected_before_adapter_calls():
    adapter = _Adapter()
    try:
        run_daily_studio([], channel_id="UC_owner", video_id="bad", surface=adapter)
    except ValueError as exc:
        assert "video_id" in str(exc)
    else:
        raise AssertionError("invalid video ID must fail")
    assert adapter.calls == []


# Spec 007 RF-11: manual "Vídeo relacionado" task for each published Short.
WEEKLY = "wwwwwwwwwww"
NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
SHORTS = [{"candidate_id": "short-1", "video_id": VIDEO, "live_id": LIVE}]


def _gameplay(video_id, status, publish_at=None, title="Vídeo da semana"):
    return {
        "kind": "gameplay",
        "title": title,
        "result": {"status": status, "video_id": video_id},
        "release": {"publish_at": publish_at},
    }


def _session(date, **candidates):
    return {"session_id": f"{date}-1", "date": date, "candidates": candidates}


def test_related_video_tasks_point_shorts_to_the_weekly_video():
    """CA-11: the edit link of the Short and the most recent gameplay that is already public."""
    sessions = [
        _session(
            "2026-12-12",
            weekly=_gameplay(WEEKLY, "SCHEDULED", "2026-12-13T20:00:00+00:00", "Semana 2"),
            # A newer cut is not the weekly video: only gameplay is a target.
            cut={
                "kind": "cuts",
                "result": {"status": "SCHEDULED", "video_id": "ccccccccccc"},
                "release": {"publish_at": "2026-12-14T10:00:00+00:00"},
            },
        ),
        _session(
            "2026-12-05",
            old=_gameplay("ooooooooooo", "SCHEDULED", "2026-12-06T20:00:00Z", "Semana 1"),
        ),
        # Scheduled for next Sunday: still private, the Studio does not offer it yet.
        _session(
            "2026-12-19",
            coming=_gameplay("nnnnnnnnnnn", "SCHEDULED", "2026-12-20T20:00:00+00:00", "Semana 3"),
        ),
    ]
    before = deepcopy((SHORTS, sessions))

    tasks = related_video_tasks(SHORTS, sessions=sessions, now=NOW)

    edit_url = f"https://studio.youtube.com/video/{VIDEO}/edit"
    assert tasks == [
        {
            "task": "Vídeo relacionado",
            "candidate_id": "short-1",
            "video_id": VIDEO,
            "edit_url": edit_url,
            "related_video_id": WEEKLY,
            "related_video_url": f"https://youtu.be/{WEEKLY}",
            "related_video_title": "Semana 2",
            "target": "weekly_video",
            "manual_task": tasks[0]["manual_task"],
        }
    ]
    assert edit_url in tasks[0]["manual_task"]
    assert f"https://youtu.be/{WEEKLY}" in tasks[0]["manual_task"]
    assert "vídeo da semana" in tasks[0]["manual_task"]
    assert (SHORTS, sessions) == before  # pure: the inputs are untouched


def test_related_video_tasks_fall_back_to_the_source_live():
    """Without a public gameplay the Short points to its source live, as before."""
    sessions = [
        _session(
            "2026-12-12",
            private=_gameplay("ppppppppppp", "VERIFIED"),  # kept private (no thumbnail yet)
            coming=_gameplay("nnnnnnnnnnn", "SCHEDULED", "2026-12-20T20:00:00+00:00"),
            pending=_gameplay("eeeeeeeeeee", "PENDENTE", "2026-12-01T20:00:00+00:00"),
            unreadable=_gameplay("uuuuuuuuuuu", "SCHEDULED", "domingo"),
            naive=_gameplay("aaaaaaaaaaa", "SCHEDULED", "2026-12-01T20:00:00"),
            no_video=_gameplay(None, "PUBLISHED"),
        )
    ]
    for known in ([], sessions):
        (task,) = related_video_tasks(SHORTS, sessions=known, now=NOW)
        assert task["related_video_id"] == LIVE
        assert task["related_video_url"] == f"https://youtu.be/{LIVE}"
        assert task["related_video_title"] is None
        assert task["target"] == "source_live"
        assert "live de origem" in task["manual_task"]


def test_gameplay_made_public_at_once_counts_from_its_session_day():
    sessions = [
        _session("2026-12-06", old=_gameplay("ooooooooooo", "SCHEDULED", "2026-12-06T20:00:00Z")),
        _session("2026-12-12", direct=_gameplay(WEEKLY, "PUBLISHED", None, "Direto")),
    ]
    (task,) = related_video_tasks(SHORTS, sessions=sessions, now=NOW)
    assert (task["related_video_id"], task["related_video_title"]) == (WEEKLY, "Direto")


def test_related_video_tasks_list_one_task_per_short_with_a_video():
    shorts = [
        {"candidate_id": "short-1", "video_id": VIDEO, "live_id": LIVE},
        {"candidate_id": "not-uploaded", "video_id": None, "live_id": LIVE},
        {"candidate_id": "no-target", "video_id": "zzzzzzzzzzz", "live_id": None},
        {"candidate_id": "short-2", "video_id": "yyyyyyyyyyy", "live_id": LIVE},
    ]
    tasks = related_video_tasks(shorts, now=NOW)
    assert [task["candidate_id"] for task in tasks] == ["short-1", "short-2"]
    assert tasks[1]["edit_url"] == "https://studio.youtube.com/video/yyyyyyyyyyy/edit"
    assert related_video_tasks([], sessions=[], now=NOW) == []


def _target_evidence(kind="short", **updates):
    return {
        "channel_id": "UC_owner",
        "video_id": VIDEO,
        "kind": kind,
        "authenticated": True,
        "evidence": "mock-target-read",
        "processing_status": "succeeded",
        "privacy": "public",
        "advanced_features": True,
        "made_for_kids": False,
        "duration_seconds": 60,
        **updates,
    }


def _capability_receipt(route):
    return {
        "channel_id": "UC_owner",
        "video_id": VIDEO,
        "route": route,
        "evidence": "mock-capability-read",
        "verified": True,
    }


def test_capability_checklist_without_access_has_no_ready_tasks_and_no_adapter_calls():
    plan = studio_capability_checklist(channel_id="UC_owner", video_id=VIDEO, kind="short")
    rows = {row["operation"]: row for row in plan}
    assert rows["related_video"]["status"] == "PENDING"
    assert rows["cover"]["route"] == "API"
    assert rows["end_screen"]["status"] == "NOT_APPLICABLE"
    assert rows["trim"]["route"] == "PROHIBITED"
    assert all(row["required"] is False for row in plan)
    adapter = _Adapter()
    assert run_daily_studio(plan, channel_id="UC_owner", video_id=VIDEO, surface=adapter) == plan
    assert adapter.calls == []


def test_capabilities_require_authenticated_exact_target_and_route():
    kwargs = {"channel_id": "UC_owner", "video_id": VIDEO, "kind": "short"}
    capabilities = {
        "cover": _capability_receipt("API"),
        "related_video": _capability_receipt("API"),
    }
    bad = studio_capability_checklist(
        **kwargs, target_evidence=_target_evidence(video_id=LIVE), capabilities=capabilities
    )
    assert "Alvo/canal" in next(row["reason"] for row in bad if row["operation"] == "cover")
    rows = {
        row["operation"]: row
        for row in studio_capability_checklist(
            **kwargs, target_evidence=_target_evidence(), capabilities=capabilities
        )
    }
    assert rows["cover"]["status"] == "PENDING"
    assert "autorização" in rows["cover"]["reason"]
    assert rows["related_video"]["status"] == "NOT_AVAILABLE"
    assert all(row["status"] != "VERIFIED" for row in rows.values())


def test_short_cover_requires_processing_and_can_use_confirmed_assisted_route():
    kwargs = {"channel_id": "UC_owner", "video_id": VIDEO, "kind": "short"}
    capabilities = {"cover": _capability_receipt("STUDIO_ASSISTED")}
    for processing, status in [("processing", "NOT_AVAILABLE"), ("succeeded", "PENDING")]:
        rows = {
            row["operation"]: row
            for row in studio_capability_checklist(
                **kwargs,
                target_evidence=_target_evidence(processing_status=processing),
                capabilities=capabilities,
            )
        }
        assert rows["cover"]["status"] == status
        assert rows["cover"]["route"] == "STUDIO_ASSISTED"


def test_live_replay_preserved_and_ab_only_public_long_form():
    for kind, privacy, ab_status in [
        ("gameplay", "public", "PENDING"),
        ("gameplay", "private", "NOT_AVAILABLE"),
        ("live_replay", "public", "NOT_APPLICABLE"),
        ("live", "public", "NOT_APPLICABLE"),
    ]:
        rows = {
            row["operation"]: row
            for row in studio_capability_checklist(
                channel_id="UC_owner",
                video_id=VIDEO,
                kind=kind,
                target_evidence=_target_evidence(kind, privacy=privacy),
                capabilities={"ab_test": _capability_receipt("STUDIO_ASSISTED")},
            )
        }
        assert rows["ab_test"]["status"] == ab_status
        assert rows["trim"]["status"] == "NOT_APPLICABLE"
        assert rows["playlist"]["route"] == "API"


def test_bound_plan_cannot_be_retargeted_or_trim_original_live():
    adapter = _Adapter()
    plan = plan_daily_studio(kind="short", live_id=LIVE)
    plan[0]["target"] = {"channel_id": "UC_owner", "video_id": LIVE}
    assert (
        run_daily_studio(plan, channel_id="UC_owner", video_id=VIDEO, surface=adapter)[0]["status"]
        == "BLOCKED"
    )
    assert adapter.calls == []
    plan = plan_daily_studio(
        kind="live",
        live_id=LIVE,
        required=["trim"],
        artifacts={"trim_start_seconds": 1, "trim_end_seconds": 3},
    )
    result = run_daily_studio(plan, channel_id="UC_owner", video_id=VIDEO, surface=adapter)
    assert next(row for row in result if row["operation"] == "trim")["status"] == "BLOCKED"
    assert not any(call[:2] == ("execute", "trim") for call in adapter.calls)


def test_reference_channel_legacy_adapter_does_not_imply_permission():
    from src.application.services.daily_short_capacity import BERTO_EDITORIAL_CHANNEL_ID

    adapter = _Adapter()
    result = run_daily_studio(
        plan_daily_studio(kind="short", live_id=LIVE),
        channel_id=BERTO_EDITORIAL_CHANNEL_ID,
        video_id=VIDEO,
        surface=adapter,
    )
    assert result[0]["status"] == "PENDING"
    assert adapter.calls == []


def test_daily_result_handoff_has_checklist_for_exact_reference_candidate_only(tmp_path):
    from src.application.services.daily_session_store import DailySessionStore
    from src.application.services.daily_short_capacity import BERTO_EDITORIAL_CHANNEL_ID
    from src.application.services.daily_workflow import DailyWorkflow

    channel = BERTO_EDITORIAL_CHANNEL_ID
    workflow = DailyWorkflow(DailySessionStore(tmp_path, channel), None, lambda _: None)
    state = {
        "channel_id": channel,
        "live_id": LIVE,
        "candidates": {key: {"kind": "shorts"} for key in ("ok", "source", "pending")},
    }
    result = {
        "results": {
            "ok": {"status": "VERIFIED", "video_id": VIDEO},
            "source": {"status": "VERIFIED", "video_id": LIVE},
            "pending": {"status": "PENDING", "video_id": "ooooooooooo"},
        }
    }
    before = deepcopy((state, result))
    handoff = workflow._with_studio_tasks(state, result)
    checklist = handoff["checklist_studio"]
    assert checklist
    assert all(task["video_id"] == VIDEO for task in handoff["tarefas_studio"])
    assert all(row["target"] == {"channel_id": channel, "video_id": VIDEO} for row in checklist)
    assert all(row["status"] != "VERIFIED" and not row["required"] for row in checklist)
    assert (state, result) == before
