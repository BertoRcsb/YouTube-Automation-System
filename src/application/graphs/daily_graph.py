"""LangGraph orchestration of the post-live chain (`live finalizada`).

finish -> fetch_vod -> media -> social_pack -> schedule_and_publish -> END

Nodes wrap the existing daily services (strangler pattern) and are idempotent:
re-running the order resumes from the persisted DailySessionStore artifacts.
Only ``schedule_and_publish`` can reach YouTube, and it does so through
``DailyWorkflow.publish`` -> ``DailyPublication`` (OrderLedger, snapshot, readback).
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from src.application.services.publication_schedule import assign_slots

DERIVATIVE_FORMATS = ("shorts", "cuts", "gameplay")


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


def _taken_slots(store: Any, session_id: str) -> list:
    from datetime import datetime

    taken = []
    for other in store.all():
        for row in other.get("candidates", {}).values():
            value = (row.get("release") or {}).get("publish_at")
            if value:
                try:
                    taken.append(datetime.fromisoformat(value.replace("Z", "+00:00")))
                except ValueError:
                    continue
    return taken


def build_post_live_graph(
    workflow: Any,
    *,
    publication_factory: Callable[[], Any],
    fetch_vod: Callable[..., dict] | None = None,
    schedule: dict | None = None,
):
    store = workflow.store

    def node_finish(state: PostLiveState) -> dict:
        result = workflow.finish(
            state["session_id"],
            sources=[Path(p) for p in state.get("sources", [])],
            live_id=state.get("live_id"),
        )
        return {"finish": result, "live_id": result.get("live_id") or state.get("live_id")}

    def after_finish(state: PostLiveState) -> str:
        if state["finish"].get("source"):
            return "media"
        return "fetch_vod" if state.get("live_id") else "blocked"

    def node_fetch_vod(state: PostLiveState) -> dict:
        session_dir = store.directory(state["session_id"])

        async def own(live_id: str) -> bool:
            client = await workflow.read_client()
            own_channel = await client.get_authenticated_channel()
            rows = await client.list_live_broadcasts(broadcast_id=live_id)
            return bool(
                rows
                and own_channel.youtube_channel_id == store.load(state["session_id"])["channel_id"]
            )

        fetch = fetch_vod
        if fetch is None:
            from src.application.services.daily_vod import fetch_own_vod as fetch
        try:
            info = fetch(
                state["live_id"],
                session_dir,
                verify_owner=lambda lid: asyncio.run(own(lid)),
                wait_seconds=state.get("wait_seconds", 0),
            )
        except Exception as exc:  # recorded with its message, never silent (RF-08)
            return {"blockers": [f"VOD: {exc}"], "status": "AGUARDANDO_MÍDIA_ORIGINAL_OU_EXPORTAÇÃO"}
        refreshed = workflow.finish(
            state["session_id"], sources=[Path(info["path"])], live_id=state["live_id"]
        )
        return {"vod": info, "finish": refreshed}

    def after_vod(state: PostLiveState) -> str:
        return "media" if state.get("finish", {}).get("source") else "blocked"

    def node_media(state: PostLiveState) -> dict:
        return {
            "media": workflow.prepare_media(
                state["session_id"], kinds=DERIVATIVE_FORMATS, sources=(), required_studio=()
            )
        }

    def node_social(state: PostLiveState) -> dict:
        """Spec 002 RF-10: local Instagram/TikTok files per ready Short; never blocks."""
        from src.application.services.daily_social_pack import build_social_pack

        data = store.load(state["session_id"])
        out_dir = store.directory(state["session_id"]) / "social"
        packs: dict[str, Any] = {}
        for key, row in data.get("candidates", {}).items():
            if row.get("kind") != "shorts" or row.get("report", {}).get("status") != "READY_FOR_REVIEW":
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
        return "end" if state.get("no_publish") else "publish"

    def node_publish(state: PostLiveState) -> dict:
        data = store.load(state["session_id"])
        ready = [
            (key, row["kind"])
            for key, row in data["candidates"].items()
            if row.get("report", {}).get("status") == "READY_FOR_REVIEW"
            and row.get("result", {}).get("status") not in {"VERIFIED", "PUBLISHED", "SCHEDULED"}
        ]
        from datetime import date

        assigned = assign_slots(
            [kind for _, kind in ready],
            live_day=date.fromisoformat(data["date"]),
            taken=_taken_slots(store, state["session_id"]),
            schedule=schedule,
        )
        slots = {ready[i][0]: when.isoformat() for i, _, when in assigned}
        result = workflow.publish(
            state["session_id"],
            publication=publication_factory(),
            kinds=DERIVATIVE_FORMATS,
            privacy=None,
            publish_at=None,
            required_studio=(),
            wait_seconds=state.get("wait_seconds", 120),
            slots=slots,
        )
        return {"publish": result, "slots": slots}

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
        or ("LOCAL_READY_FOR_REVIEW" if no_publish else "PUBLICAÇÃO_PROCESSADA"),
        "live_id": final.get("live_id"),
        "source": final.get("finish", {}).get("source"),
        "vod": final.get("vod"),
        "blockers": final.get("blockers", []),
        "media": final.get("media"),
        "social": final.get("social"),
        "slots": final.get("slots"),
        "publish": final.get("publish"),
    }
