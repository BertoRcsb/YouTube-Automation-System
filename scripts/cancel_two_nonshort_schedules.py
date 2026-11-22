#!/usr/bin/env python3
"""Cancel publication of the two 3:01 vertical uploads, leaving them private."""

from __future__ import annotations

import asyncio
import json

from src.infrastructure.youtube.youtube_client import YouTubeClient
from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient
from src.interfaces.cli.main import get_secret_provider


VIDEO_IDS = ("vjSEtPSQ9M8", "MKov0a_xup0")
EXPECTED_CHANNEL_ID = "UC6nfEaEIdeBvJzt_jTfE0Dw"


async def main() -> None:
    credentials = await YouTubeOAuthClient(
        get_secret_provider()
    ).get_authenticated_service()
    client = YouTubeClient(credentials)
    channel = await client.get_authenticated_channel()
    if channel.youtube_channel_id != EXPECTED_CHANNEL_ID:
        raise RuntimeError(
            f"authenticated channel mismatch: {channel.youtube_channel_id}"
        )

    for video_id in VIDEO_IDS:
        before_response = await asyncio.to_thread(
            client.service.videos()
            .list(part="snippet,status,contentDetails", id=video_id)
            .execute
        )
        items = before_response.get("items", [])
        if not items:
            raise RuntimeError(f"video not found: {video_id}")
        before = items[0]
        before_status = dict(before.get("status", {}))
        update_status = dict(before_status)
        update_status["privacyStatus"] = "private"
        update_status.pop("publishAt", None)

        # YouTube can ignore a null publishAt while the resource is already
        # private.  A temporary unlisted state cancels the schedule without
        # ever publishing the video, after which we immediately restore it to
        # private and verify that publishAt is gone.
        if before_status.get("publishAt"):
            unlisted_status = dict(update_status)
            unlisted_status["privacyStatus"] = "unlisted"
            await asyncio.to_thread(
                client.service.videos()
                .update(
                    part="status",
                    body={"id": video_id, "status": unlisted_status},
                )
                .execute
            )
            unlisted_response = await asyncio.to_thread(
                client.service.videos()
                .list(part="status", id=video_id)
                .execute
            )
            unlisted_readback = unlisted_response.get("items", [])[0].get(
                "status", {}
            )
            if (
                unlisted_readback.get("privacyStatus") != "unlisted"
                or unlisted_readback.get("publishAt")
            ):
                raise RuntimeError(
                    f"unlisted transition failed for {video_id}: "
                    f"{unlisted_readback}"
                )

        await asyncio.to_thread(
            client.service.videos()
            .update(
                part="status",
                body={"id": video_id, "status": update_status},
            )
            .execute
        )
        after_response = await asyncio.to_thread(
            client.service.videos()
            .list(part="snippet,status,contentDetails", id=video_id)
            .execute
        )
        after = after_response.get("items", [])[0]
        after_status = after.get("status", {})
        if after_status.get("privacyStatus") != "private" or after_status.get(
            "publishAt"
        ):
            raise RuntimeError(
                f"schedule cancellation readback failed for {video_id}: {after_status}"
            )
        print(
            json.dumps(
                {
                    "video_id": video_id,
                    "title": after.get("snippet", {}).get("title"),
                    "duration": after.get("contentDetails", {}).get("duration"),
                    "before_privacy": before_status.get("privacyStatus"),
                    "before_publishAt": before_status.get("publishAt"),
                    "after_privacy": after_status.get("privacyStatus"),
                    "after_publishAt": after_status.get("publishAt"),
                },
                ensure_ascii=False,
            ),
            flush=True,
        )


try:
    from scripts._remote_write_handoff import refuse
except ModuleNotFoundError:
    from _remote_write_handoff import refuse

if __name__ == "__main__":
    refuse("cancel_two_nonshort_schedules.py", supported="Unschedule/privacy changes are not a Gateway operation.")

