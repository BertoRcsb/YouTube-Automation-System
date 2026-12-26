"""LangGraph orchestration of the post-live chain (`live finalizada`).

finish -> fetch_vod -> media -> social_pack -> schedule_and_publish -> END

Nodes wrap the existing daily services (strangler pattern) and are idempotent:
re-running the order resumes from the persisted DailySessionStore artifacts.
Only ``schedule_and_publish`` can reach YouTube, and it does so through
``DailyWorkflow.publish`` -> ``DailyPublication`` (OrderLedger, snapshot, readback).
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from src.application.services.daily_publication import DailyPublication
from src.application.services.daily_short_capacity import (
    BERTO_EDITORIAL_CHANNEL_ID,
    prepare_one_daily_short,
)
from src.application.services.daily_workflow import DailyWorkflow
from src.application.services.publication_schedule import (
    DERIVATIVE_FORMATS,  # noqa: F401  default formats; re-exported under the same name
    MIN_LEAD,
    assign_slots,
    channel_schedule,
    post_live_policy,
)


class PostLiveState(TypedDict, total=False):
    session_id: str
    live_id: str | None
    sources: list[str]
    no_publish: bool
    wait_seconds: int
    finish: dict
    vod: dict
    media: dict
    social: dict
    publish: dict
    slots: dict[str, str]
    status: str
    blockers: list[str]


def _taken_slots(store: Any, session_id: str, leaving: frozenset[str] = frozenset()) -> list:
    """Slots held by the candidates of every session.

    ``leaving`` names candidates of ``session_id`` that are about to get a new
    slot: the one they leave is free and must not fill its day (``max_per_day``).
    """
    from datetime import datetime

    taken = []
    for other in store.all():
        own = other.get("session_id") == session_id
        for key, row in other.get("candidates", {}).items():
            if own and key in leaving:
                continue
            value = (row.get("release") or {}).get("publish_at")
            if value:
                try:
                    taken.append(datetime.fromisoformat(value.replace("Z", "+00:00")))
                except ValueError:
                    continue
    return taken


def publish_in_slots(
    workflow: DailyWorkflow,
    session_id: str,
    publication: DailyPublication,
    *,
    kinds: Sequence[str],
    wait_seconds: int,
    candidate_id: str | None = None,
    schedule: dict | None = None,
    resume_delay: float = 15.0,
) -> dict:
    from src.application.services.daily_session_store import file_lock
    from src.application.services.daily_workflow import require_daily_publication_allowed

    require_daily_publication_allowed(_session_channel(workflow.store, session_id))
    with file_lock(workflow.store.directory(session_id).parent / ".publication-schedule.lock"):
        return _publish_in_slots(
            workflow,
            session_id,
            publication,
            kinds,
            wait_seconds,
            candidate_id,
            schedule,
            resume_delay,
        )


RETRYABLE_STATUSES = frozenset({"PENDENTE", "PENDING"})


def _publish_in_slots(
    workflow: DailyWorkflow,
    session_id: str,
    publication: DailyPublication,
    kinds: Sequence[str],
    wait_seconds: int,
    candidate_id: str | None,
    schedule: dict | None,
    resume_delay: float = 15.0,
) -> dict:
    store = workflow.store
    data = store.load(session_id)
    ready = [
        (key, row["kind"])
        for key, row in data["candidates"].items()
        if (not kinds or row["kind"] in kinds)
        and (not candidate_id or key == candidate_id)
        and row.get("report", {}).get("status") == "READY_FOR_REVIEW"
        and (
            row.get("existing_package_path")
            or row.get("result", {}).get("status") not in {"VERIFIED", "PUBLISHED", "SCHEDULED"}
        )
    ]
    from datetime import date

    async def occupied():
        return await channel_schedule(await workflow.read_client(), data["channel_id"])

    from datetime import UTC, datetime

    remote = asyncio.run(occupied()) if ready else {}
    now = datetime.now(UTC)

    def still_ahead(value: str) -> bool:
        # Spec 007 RF-08: a slot that passed (or is closer than MIN_LEAD) is never
        # reused; an unreadable or naive value also asks for a new slot.
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")) - now >= MIN_LEAD
        except (AttributeError, TypeError, ValueError):
            return False

    slots = {}
    pending = []
    for key, kind in ready:
        row = data["candidates"][key]
        existing_id = row.get("existing_video_id") or row.get("result", {}).get("video_id")
        existing_time = remote.get(existing_id)
        previous = (row.get("release") or {}).get("publish_at")
        if existing_time and existing_time > now:
            slots[key] = existing_time.isoformat()
        elif previous and row.get("order_id") and still_ahead(previous):
            slots[key] = previous
        else:
            pending.append((key, kind))
    assigned = assign_slots(
        [kind for _, kind in pending],
        live_day=date.fromisoformat(data["date"]),
        taken=[
            *_taken_slots(store, session_id, frozenset(key for key, _ in pending)),
            *remote.values(),
        ],
        schedule=schedule,
    )
    slots.update({pending[i][0]: when.isoformat() for i, _, when in assigned})

    def run(only: str | None) -> dict:
        return workflow.publish(
            session_id,
            publication=publication,
            kinds=kinds,
            privacy=None,
            publish_at=None,
            required_studio=(),
            wait_seconds=wait_seconds,
            slots=slots,
            candidate_id=only,
        )

    result = run(candidate_id)
    # A candidate that stopped on a recoverable error (timeout, readback race) is
    # resumed once on the same video ID; the gateway is idempotent, so this never
    # uploads twice. FAILED_BLOCKING is a decision, not a glitch, and is not retried.
    retryable = [
        key
        for key, row in (result.get("results") or {}).items()
        if isinstance(row, dict) and row.get("status") in RETRYABLE_STATUSES
    ]
    for key in retryable:
        time.sleep(resume_delay)
        again = run(key)
        result["results"][key] = (again.get("results") or {}).get(key, result["results"][key])
        if again.get("tarefas_studio"):
            # The first pass listed no Studio task for a candidate that was still pending.
            result["tarefas_studio"] = [
                *(result.get("tarefas_studio") or []),
                *again["tarefas_studio"],
            ]
    return {"publish": result, "slots": slots}


# Spec 033 is specific to the verified owner session, not the global profile.


def _session_channel(store: Any, session_id: str) -> str:
    session = store.load(session_id)
    channel = session.get("channel_id")
    if (
        session.get("session_id") != session_id
        or not isinstance(channel, str)
        or not channel.strip()
        or getattr(store, "channel_id", channel) != channel
    ):
        raise ValueError("Sessão e canal não correspondem.")
    return channel


def build_post_live_graph(
    workflow: Any,
    *,
    publication_factory: Callable[[], Any],
    fetch_vod: Callable[..., dict] | None = None,
    schedule: dict | None = None,
):
    store = workflow.store
    # Spec 007 RF-06: the schedule file says which formats this chain prepares
    # and publishes; without its `post_live` key, DERIVATIVE_FORMATS stand.
    # Read before any node runs, so a bad policy stops the order before `finish`.
    policy = post_live_policy(schedule)

    def node_finish(state: PostLiveState) -> dict:
        channel = _session_channel(store, state["session_id"])
        result = workflow.finish(
            state["session_id"],
            sources=[Path(p) for p in state.get("sources", [])],
            live_id=state.get("live_id"),
        )
        return {
            "finish": result,
            "live_id": result.get("live_id") or state.get("live_id"),
            "no_publish": bool(state.get("no_publish") or channel == BERTO_EDITORIAL_CHANNEL_ID),
        }

    def after_finish(state: PostLiveState) -> str:
        if state["finish"].get("source"):
            return "media"
        return "fetch_vod" if state.get("live_id") else "blocked"

    def node_fetch_vod(state: PostLiveState) -> dict:
        live_id = state.get("live_id")
        if not live_id:
            return {
                "blockers": ["VOD: identificador da live ausente."],
                "status": "AGUARDANDO_MÍDIA_ORIGINAL_OU_EXPORTAÇÃO",
            }
        session_dir = store.directory(state["session_id"])

        async def own(live_id: str) -> str | bool:
            client = await workflow.read_client()
            own_channel = await client.get_authenticated_channel()
            rows = await client.list_live_broadcasts(broadcast_id=live_id)
            channel = _session_channel(store, state["session_id"])
            if own_channel.youtube_channel_id != channel:
                return False
            return (
                channel
                if any(
                    row.get("broadcast_id") == live_id and row.get("channel_id") == channel
                    for row in rows
                )
                else False
            )

        fetch: Callable[..., dict]
        if fetch_vod is None:
            from src.application.services.daily_vod import fetch_own_vod

            fetch = fetch_own_vod
        else:
            fetch = fetch_vod
        try:
            info = fetch(
                live_id,
                session_dir,
                verify_owner=lambda lid: asyncio.run(own(lid)),
                wait_seconds=state.get("wait_seconds", 0),
            )
        except Exception as exc:  # recorded with its message, never silent (RF-08)
            return {
                "blockers": [f"VOD: {exc}"],
                "status": "AGUARDANDO_MÍDIA_ORIGINAL_OU_EXPORTAÇÃO",
            }
        refreshed = workflow.finish(
            state["session_id"], sources=[Path(info["path"])], live_id=live_id
        )
        # Record the verified VOD identity only if ingestion actually selected the exact
        # locally fetched file. Arbitrary exports/OBS recordings never inherit this proof.
        selected = refreshed.get("source") or {}
        exact = session_dir / "source" / f"live-{live_id}.mp4"
        from src.application.services.daily_vod import read_vod_receipt

        channel = _session_channel(store, state["session_id"])
        receipt = read_vod_receipt(exact, live_id, channel)
        if (
            receipt
            and info.get("verified_receipt") == receipt
            and info.get("origin") == "own_channel_vod"
            and selected.get("sha256") == receipt["sha256"]
            and selected.get("path")
            and Path(info["path"]).resolve() == exact.resolve()
            and Path(selected["path"]).resolve() == exact.resolve()
        ):
            with store.lock(state["session_id"]):
                persisted = store.load(state["session_id"])
                if (persisted.get("source") or {}).get("sha256") == selected["sha256"]:
                    persisted["priority_vod_identity"] = {
                        "live_id": live_id,
                        "sha256": selected["sha256"],
                        "origin": "own_channel_vod",
                        "channel_id": channel,
                        "receipt_schema": 1,
                    }
                    store.save(persisted)
        return {"vod": info, "finish": refreshed}

    def after_vod(state: PostLiveState) -> str:
        return "media" if state.get("finish", {}).get("source") else "blocked"

    def node_media(state: PostLiveState) -> dict:
        channel = _session_channel(store, state["session_id"])
        if channel == BERTO_EDITORIAL_CHANNEL_ID:
            media = prepare_one_daily_short(workflow, state["session_id"])
            status = media.get("status")
            return {"media": media, **({"status": status} if status else {})}
        kinds = policy["formats"]
        limit = policy["shorts_per_live"]
        return {
            "media": workflow.prepare_media(
                state["session_id"],
                kinds=kinds,
                sources=(),
                required_studio=(),
                **({} if limit is None else {"shorts_limit": limit}),
            )
        }

    def node_social(state: PostLiveState) -> dict:
        """Spec 002 RF-10: local Instagram/TikTok files per ready Short; never blocks."""
        from src.application.services.daily_social_pack import build_social_pack

        data = store.load(state["session_id"])
        out_dir = store.directory(state["session_id"]) / "social"
        packs: dict[str, Any] = {}
        candidates = data.get("candidates", {})
        if _session_channel(store, state["session_id"]) == BERTO_EDITORIAL_CHANNEL_ID:
            # Spec 033: a social derivative must correspond to the one Short
            # prepared by this run, not historical READY candidates.
            def skipped(reason: str) -> dict:
                return {"social": {"dir": str(out_dir), "items": {}, "status": reason}}

            media = state.get("media") or {}
            shorts = (media.get("formats") or {}).get("shorts") or {}
            selected = shorts.get("candidates")
            if (
                shorts.get("status") != "READY_FOR_REVIEW"
                or not isinstance(selected, list)
                or len(selected) != 1
                or not isinstance(selected[0], dict)
            ):
                return skipped("SHORT_SELECTION_UNVERIFIED")
            summary = selected[0]
            key = summary.get("candidate_id")
            row = candidates.get(key) if isinstance(key, str) else None
            if (
                not isinstance(row, dict)
                or row.get("kind") != "shorts"
                or summary.get("kind") != "shorts"
                or row.get("report", {}).get("status") != "READY_FOR_REVIEW"
                or not summary.get("video_path")
                or summary["video_path"] != row.get("video_path")
            ):
                return skipped("SHORT_SELECTION_UNVERIFIED")
            from src.application.services.shorts_editorial_gate import short_review_reasons

            if short_review_reasons(row):
                return skipped("SHORT_EDITORIAL_REVIEW_REQUIRED")
            candidates = {key: row}
        for key, row in candidates.items():
            if (
                row.get("kind") != "shorts"
                or row.get("report", {}).get("status") != "READY_FOR_REVIEW"
            ):
                continue
            if (out_dir / f"{key}.json").is_file():
                packs[key] = str(out_dir / f"{key}.json")
                continue
            try:
                packs[key] = build_social_pack({**row, "candidate_id": key}, out_dir)["mp4"]
            except Exception as exc:  # the social files never block YouTube publication
                packs[key] = {"error": " ".join(f"{type(exc).__name__}: {exc}".split())[:300]}
        return {"social": {"dir": str(out_dir), "items": packs}}

    def after_media(state: PostLiveState) -> str:
        channel = _session_channel(store, state["session_id"])
        return (
            "end" if state.get("no_publish") or channel == BERTO_EDITORIAL_CHANNEL_ID else "publish"
        )

    def node_publish(state: PostLiveState) -> dict:
        if _session_channel(store, state["session_id"]) == BERTO_EDITORIAL_CHANNEL_ID:
            return {"status": "LOCAL_READY_FOR_REVIEW"}
        return publish_in_slots(
            workflow,
            state["session_id"],
            publication_factory(),
            kinds=policy["formats"],
            wait_seconds=state.get("wait_seconds", 120),
            schedule=schedule,
        )

    def node_blocked(state: PostLiveState) -> dict:
        return {"status": state.get("status") or "BLOQUEADO"}

    graph = StateGraph(PostLiveState)
    graph.add_node("finish", node_finish)
    graph.add_node("fetch_vod", node_fetch_vod)
    graph.add_node("media", node_media)
    graph.add_node("social", node_social)
    graph.add_node("publish", node_publish)
    graph.add_node("blocked", node_blocked)
    graph.add_edge(START, "finish")
    graph.add_conditional_edges(
        "finish", after_finish, {"media": "media", "fetch_vod": "fetch_vod", "blocked": "blocked"}
    )
    graph.add_conditional_edges("fetch_vod", after_vod, {"media": "media", "blocked": "blocked"})
    graph.add_edge("media", "social")
    graph.add_conditional_edges("social", after_media, {"publish": "publish", "end": END})
    graph.add_edge("publish", END)
    graph.add_edge("blocked", END)
    return graph.compile()


def run_post_live(
    workflow: Any,
    *,
    session_id: str,
    live_id: str | None,
    sources: Sequence[Path],
    no_publish: bool,
    wait_seconds: int,
    publication_factory: Callable[[], Any],
    **kwargs: Any,
) -> dict:
    graph = build_post_live_graph(workflow, publication_factory=publication_factory, **kwargs)
    final = graph.invoke(
        {
            "session_id": session_id,
            "live_id": live_id,
            "sources": [str(p) for p in sources],
            "no_publish": no_publish,
            "wait_seconds": wait_seconds,
        }
    )
    return {
        "session_id": session_id,
        "status": final.get("status")
        or ("LOCAL_READY_FOR_REVIEW" if final.get("no_publish") else "PUBLICAÇÃO_PROCESSADA"),
        "live_id": final.get("live_id"),
        "source": final.get("finish", {}).get("source"),
        "vod": final.get("vod"),
        "blockers": final.get("blockers", []),
        "media": final.get("media"),
        "social": final.get("social"),
        "slots": final.get("slots"),
        "publish": final.get("publish"),
    }
