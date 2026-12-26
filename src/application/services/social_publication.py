"""Prepare, authorize, reconcile and measure cross-posted Shorts."""

import hashlib
import json
import math
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

from src.application.services.daily_session_store import SAO_PAULO, file_lock, read_json, write_json
from src.application.services.instagram_cadence import (
    BERTO_CHANNEL,
    plan_instagram_slots,
    reconcile_instagram_inventory,
    verify_instagram_send,
)
from src.application.services.learning.ledger_store import record_observation
from src.application.services.shorts_visual_evidence import sha256_file
from src.application.services.social_inventory import instant
from src.infrastructure.social.direct import SocialPublishError, TikTokAuditRequiredError

NETWORKS = ("instagram", "tiktok")
WINDOWS = {"instagram": (19, 0), "tiktok": (20, 0)}
DAILY_ORDER = "publicar nas redes"
BACKFILL_ORDER = "publicar lote nas redes"
ORDERS = {DAILY_ORDER, BACKFILL_ORDER}
BACKFILL_HORIZON_DAYS = 45
CHECKPOINTS = (24, 168, 672)
NATIVE_METRICS = {
    "completion_rate",
    "averageTimeWatched",
    "shares",
    "reach",
    "views",
    "saves",
    "follows",
}


MAX_REEL_VIDEO_BPS = 10_000_000
MAX_SEND_ATTEMPTS = 3
RETRY_WINDOW = timedelta(hours=6)


def recoverable(item, now):
    """Whether a send that stopped or was refused may be tried again without a new order.

    Only Instagram, where ``publish`` creates a container and nothing is posted when it
    fails. ``released_at`` marks items released under this rule, so older records are
    never sent by surprise. ``UNCERTAIN`` is never retried.
    """
    released = item.get("released_at")
    return (
        bool(released)
        and item.get("network") == "instagram"
        and item.get("status") in {"READY", "REJECTED"}
        and item.get("attempts", 0) < MAX_SEND_ATTEMPTS
        and now - instant(released) <= RETRY_WINDOW
    )


def _publish_error_detail(exc: BaseException) -> str:
    """Short, secret-free reason a destination refused a post (kept on the rejected item).

    The destination message is the exception text; when it came from an HTTP failure,
    the status code and the start of the response body (Meta's error code and message)
    are added. Tokens travel in the request body or headers, never in this text.
    """
    detail = str(exc)[:200]
    cause = exc.__cause__
    response = getattr(cause, "response", None)
    if response is not None:
        detail += f" | HTTP {response.status_code}: {response.text[:300]}"
    elif cause is not None:
        detail += f" | {type(cause).__name__}: {str(cause)[:200]}"
    return detail


def _media(source, output, variant):
    probe = json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_streams",
                "-show_format",
                "-of",
                "json",
                source,
            ]
        )
    )
    video = next((s for s in probe["streams"] if s["codec_type"] == "video"), None)
    audio = next((s for s in probe["streams"] if s["codec_type"] == "audio"), None)
    if not video or not audio or video["width"] * 16 != video["height"] * 9:
        raise ValueError("A origem deve ser um MP4 9:16 com áudio.")
    duration = float(probe["format"]["duration"])
    start = float(variant.get("start_seconds", 0))
    end = float(variant.get("end_seconds", duration))
    cover = int(variant["cover_ms"])
    if not (
        0 <= start < end <= duration
        and 3 <= end - start <= 180
        and 0 <= cover < (end - start) * 1000
    ):
        raise ValueError("Intervalo ou quadro de capa fora dos limites.")
    # A file above ~10 Mbps (e.g. 60 fps at crf 17) made Meta answer "ProcessingFailedError",
    # so it is re-encoded under a cap instead of being sent as it is.
    light = int(video.get("bit_rate") or probe["format"].get("bit_rate") or 0) <= MAX_REEL_VIDEO_BPS
    if (
        start == 0
        and end == duration
        and video["codec_name"] == "h264"
        and audio["codec_name"] == "aac"
        and light
    ):
        return Path(source), end - start
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-y",
            "-ss",
            str(start),
            "-i",
            source,
            "-t",
            str(end - start),
            "-map",
            "0:v:0",
            "-map",
            "0:a:0",
            "-c:v",
            "libx264",
            "-crf",
            "17",
            "-maxrate",
            "8M",
            "-bufsize",
            "16M",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            str(output),
        ],
        check=True,
    )
    return output, end - start


def _slots(now, remote, count, preferred=None, network="instagram"):
    local = now.astimezone(SAO_PAULO)
    reserved = [
        instant(post["dueAt"]).astimezone(SAO_PAULO)
        for post in remote
        if post.get("dueAt") and post["status"] in {"scheduled", "sending", "sent"}
    ]
    week = [slot for slot in reserved if abs(slot.date() - local.date()).days < 7]
    scheduled = sum(post["status"] == "scheduled" for post in remote)
    limit = max(0, min(count, 7 - len(week), 10 - scheduled))
    dates = {slot.date() for slot in week}
    result: list[str] = []
    for offset in range(7):
        day = local + timedelta(days=offset)
        hour, minute = preferred or WINDOWS[network]
        due = day.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if len(result) < limit and day.date() not in dates and due > local + timedelta(minutes=15):
            result.append(due.astimezone(UTC).isoformat())
    return result


def _backfill_slots(now, queue, count, times, immediate=False):
    """Free ``times`` (HH:MM, Brasília) from today on, earliest first, ``count`` at most.

    Unlike ``_slots`` there is no one-per-day or weekly cap: the owner fixes how many
    Reels a day the batch publishes. A slot already occupied by another post of the
    network, in the past or less than 15 minutes ahead is skipped.
    """
    if immediate:
        # Owner's "agora": every item is due at the next scheduler pass.
        return [(now + timedelta(minutes=1)).isoformat()] * count
    local = now.astimezone(SAO_PAULO)
    busy = {
        instant(post["dueAt"]).replace(second=0, microsecond=0)
        for post in queue
        if post.get("dueAt")
    }
    result: list[str] = []
    for offset in range(BACKFILL_HORIZON_DAYS):
        day = local + timedelta(days=offset)
        for value in times:
            hour, minute = (int(part) for part in value.split(":"))
            due = day.replace(hour=hour, minute=minute, second=0, microsecond=0)
            utc = due.astimezone(UTC)
            if len(result) >= count:
                return result
            if due > local + timedelta(minutes=15) and utc not in busy:
                result.append(utc.isoformat())
    return result


def cancel_backfill(storage, now=None):
    """Archive the batch items that were scheduled but not yet sent (spec 010).

    Only ``READY``/``SCHEDULED`` items of a ``publicar lote nas redes`` package with no
    remote id move to ``state["archived"]`` as ``CANCELLED``; nothing is deleted. Items
    already sent, uncertain or published are never touched. The same Short can then be
    reviewed and scheduled again.
    """
    root = storage / "social_shorts"
    now = now or datetime.now(UTC)
    with file_lock(root / ".lock"):
        path = root / "state.json"
        state = read_json(path) if path.is_file() else {"items": {}}
        archived = state.setdefault("archived", [])
        cancelled, kept = [], {}
        for key, item in state["items"].items():
            package = root / item.get("package_id", "") / "READY_FOR_REVIEW.json"
            batch = (
                item["status"] in {"READY", "SCHEDULED"}
                and not item.get("remote_id")
                and package.is_file()
                and read_json(package).get("owner_order") == BACKFILL_ORDER
            )
            if batch:
                archived.append({**item, "status": "CANCELLED", "cancelled_at": now.isoformat()})
                cancelled.append(item["video_id"])
            else:
                kept[key] = item
        state["items"] = kept
        write_json(path, state)
    return {"status": "LOTE_CANCELADO", "cancelled": cancelled, "kept": len(kept)}


class SocialPublication:
    def __init__(
        self,
        storage,
        publisher,
        delivery,
        accounts,
        *,
        destination=None,
        now=None,
        channel_id=None,
        clock=None,
    ):
        self.root = storage / "social_shorts"
        self.learning = storage / "learning"
        self.publisher = publisher
        self.delivery = delivery
        self.accounts = accounts
        # Only the networks that were actually configured take part in a batch,
        # so an Instagram-only setup never waits on, or touches, TikTok.
        self.networks = tuple(network for network in NETWORKS if network in accounts)
        self.destination = destination
        self.channel_id = channel_id
        if now is not None and clock is not None:
            raise ValueError("Informe somente now fixo ou clock.")
        self._fixed_now = now
        self._clock = clock if clock is not None else lambda: datetime.now(UTC)

    @property
    def now(self):
        # Production reads the clock at each decision, including after slow
        # remote inventory/delivery calls. Explicit now remains deterministic.
        return self._fixed_now if self._fixed_now is not None else self._clock()

    @now.setter
    def now(self, value):
        self._fixed_now = value

    def _preflight(self):
        for network, account in self.accounts.items():
            self.publisher.verify_profile(network, account)

    def _guarded_instagram(self):
        return self.channel_id == BERTO_CHANNEL and "instagram" in self.accounts

    def _instagram_reservations(self, state, *, send_item=None):
        account = self.accounts["instagram"]
        if (
            not account.get("id")
            or account.get("handle", "").lstrip("@").casefold() != "gameplay_do_berto"
        ):
            raise ValueError("Conta do Instagram diferente do perfil autorizado.")
        provider = getattr(self.publisher, "instagram_inventory", None)
        if provider is None:
            raise ValueError("Inventario completo do Instagram indisponivel.")
        snapshot = provider(account, self.now)
        # Evaluate freshness against the clock AFTER retrieval, not the
        # request start time. Use that same instant to check the BRT send day.
        checked_at = self.now
        reservations = reconcile_instagram_inventory(
            snapshot, account_id=account["id"], now=checked_at, state=state
        )
        if send_item is not None:
            verify_instagram_send(send_item, now=checked_at, reservations=reservations)
        return reservations

    def _guard_instagram_send(self, item, state):
        if self._guarded_instagram() and item["network"] == "instagram":
            self._instagram_reservations(state, send_item=item)

    def _save(self, state):
        write_json(self.root / "state.json", state)

    def _state(self):
        path = self.root / "state.json"
        return read_json(path) if path.is_file() else {"items": {}}

    def _key(self, video_id, network):
        return f"{video_id}:{network}:{self.accounts[network]['id']}"

    def _advance(self, item, state):
        package = self.root / item["package_id"] / "READY_FOR_REVIEW.json"
        if sha256_file(package) != item["package_sha256"]:
            raise ValueError("O pacote autorizado mudou.")
        ready = read_json(package)
        if (
            ready["owner_order"] not in ORDERS
            or ready.get("destination") != self.destination
            or ready["items"][item["key"]] != {k: item[k] for k in ready["items"][item["key"]]}
            or self.accounts[item["network"]]["id"] != item["account"]
        ):
            raise ValueError("O item difere da autorização registrada.")
        if self._guarded_instagram() and item["network"] == "instagram":
            if ready.get("instagram_cadence_version") != 1:
                raise ValueError("Reserva anterior a RF14 exige revisao antes de novo envio.")
            # Check even before moving a future READY item to SCHEDULED.
            self._instagram_reservations(state)
        if item["status"] == "UNCERTAIN":
            # A timed-out direct API call has no safe remote id to reconcile.
            # Do not retry it automatically and risk publishing a duplicate.
            return
        if item["status"] == "SCHEDULED" and instant(item["due_at"]) <= self.now:
            self._guard_instagram_send(item, state)
            item["status"] = "READY"
            self._save(state)
        if item["status"] not in {"READY", "REJECTED"}:
            return
        if instant(item["due_at"]) > self.now:
            item["status"] = "SCHEDULED"
            self._save(state)
            return
        self._guard_instagram_send(item, state)
        if "released_at" not in item:
            item["released_at"] = self.now.isoformat()
            self._save(state)
        if sha256_file(Path(item["asset"])) != item["asset_sha256"]:
            raise ValueError("O arquivo aprovado mudou.")
        if item["network"] == "instagram" and self.delivery is not None:
            self._guard_instagram_send(item, state)
            item["url"] = self.delivery.put(item)
        # Delivery and hashing may take minutes or cross midnight. Do not
        # mutate Meta or record an attempted create with an expired permit.
        self._guard_instagram_send(item, state)
        item["status"] = "UNCERTAIN"
        item["attempts"] = item.get("attempts", 0) + 1
        self._save(state)
        try:
            item["remote_id"] = self.publisher.publish(item, item.get("url"))
        except TikTokAuditRequiredError:
            item["status"] = "BLOCKED_TIKTOK_AUDIT"
        except SocialPublishError as exc:
            item["status"] = (
                "UNCERTAIN"
                if self._guarded_instagram() and item["network"] == "instagram"
                else "REJECTED"
            )
            item["last_error"] = _publish_error_detail(exc)
        else:
            item["status"] = "SUBMITTED"
            item.pop("last_error", None)
        self._save(state)

    def _sync(self, item, state, native):
        if not item.get("remote_id"):
            return
        if (
            item["status"] == "PUBLISHED"
            and not item.get("url")
            and (self.now - instant(item["published_at"]) > timedelta(hours=708))
        ):
            self._metrics(item, {}, native)
            return
        if item["account"] != self.accounts[item["network"]]["id"]:
            return
        guarded_container = (
            self._guarded_instagram()
            and item["network"] == "instagram"
            and str(item["remote_id"]).startswith("container:")
        )
        if guarded_container:
            if item.get("promotion_attempted"):
                raise ValueError("Promocao anterior incerta; conciliacao manual necessaria.")
            # The adapter's read can publish a finished container: it is a write.
            if self._guarded_instagram():
                package = self.root / item["package_id"] / "READY_FOR_REVIEW.json"
                if sha256_file(package) != item["package_sha256"]:
                    raise ValueError("O pacote autorizado mudou.")
                ready = read_json(package)
                if (
                    ready.get("instagram_cadence_version") != 1
                    or ready["owner_order"] not in ORDERS
                    or ready.get("destination") != self.destination
                    or ready["items"][item["key"]]
                    != {k: item[k] for k in ready["items"][item["key"]]}
                    or sha256_file(Path(item["asset"])) != item["asset_sha256"]
                ):
                    raise ValueError("O item difere da autorizacao registrada.")
                self._guard_instagram_send(item, state)
        if guarded_container:
            reader = getattr(self.publisher, "read_guarded_instagram", None)
            if reader is None:
                raise ValueError("Adaptador sem controle de promocao idempotente.")

            def claim():
                # A container-status read may be slow. Re-fetch and validate
                # the inventory immediately before the media_publish claim.
                self._guard_instagram_send(item, state)
                item["promotion_attempted"] = True
                item["status"] = "UNCERTAIN"
                self._save(state)

            post = reader(item, claim)
        else:
            post = self.publisher.read(item)
        if post.get("remote_id"):
            item["remote_id"] = post["remote_id"]
            if guarded_container and item["remote_id"].startswith("media:"):
                item["status"] = "SUBMITTED"
                self._save(state)
        if post.get("status") == "published":
            if (
                self._guarded_instagram()
                and item["network"] == "instagram"
                and (not post.get("externalLink") or not post.get("sentAt"))
            ):
                raise ValueError("Readback do Instagram sem link ou horario confirmado.")
            item.update(
                status="PUBLISHED",
                url_public=post.get("externalLink"),
                published_at=post.get("sentAt") or self.now.isoformat(),
            )
            self._save(state)
            if item.get("url"):
                self.delivery.remove(item)
                item.pop("url")
        elif post.get("status") == "failed":
            item["status"] = "FAILED"
        self._save(state)
        if item["status"] == "PUBLISHED":
            self._metrics(item, post, native)

    def _metrics(self, item, post, native):
        published = instant(item["published_at"])
        metrics: dict[str, tuple[int | float, str | None]] = {
            key: (value, None)
            for key, value in (post.get("metrics") or {}).items()
            if isinstance(value, (int, float)) and not isinstance(value, bool)
        }
        # Platform read endpoints return the publication timestamp, not always
        # the time at which the counters were read.  The scheduler's observation
        # time is the trustworthy fallback for checkpoint age.
        updated = post.get("metricsUpdatedAt") or self.now.isoformat()
        inputs = []
        if updated and instant(updated) >= published:
            inputs.append((updated, item["network"], metrics))
        for row in native:
            if row["url"] != item["url_public"]:
                continue
            values: dict[str, tuple[int | float, str | None]] = {
                key: (value, None)
                for key, value in row["metrics"].items()
                if key in NATIVE_METRICS
                and isinstance(value, (int, float))
                and not isinstance(value, bool)
                and math.isfinite(value)
                and value >= 0
                and (key != "completion_rate" or value <= 100)
            }
            if published <= instant(row["observed_at"]) <= self.now:
                inputs.append((row["observed_at"], "native", values))

        with file_lock(self.learning / ".daily-learning.lock"):
            for observed, source, values in inputs:
                age = (instant(observed) - published).total_seconds() / 3600
                checkpoint = max(
                    (hour for hour in CHECKPOINTS if hour <= age <= hour + 36), default=None
                )
                if not checkpoint:
                    continue
                denominator = "reach" if item["network"] == "instagram" else "views"
                scale = values.get(denominator, (None, None))[0]
                for metric in ("shares", "saves", "follows"):
                    total = values.get(metric, (None, None))[0]
                    if total is not None and scale:
                        values[f"{metric}_per_1000_{denominator}"] = (1000 * total / scale, "rate")
                for metric, (value, unit) in values.items():
                    record_observation(
                        "shorts_performance",
                        f"social:{item['key']}:{checkpoint}:{metric}",
                        value=value,
                        source=source,
                        evidence_id=f"{source}:{observed}:{value}",
                        observed_at=observed,
                        dimensions={
                            "age_hours": age,
                            "checkpoint": checkpoint,
                            "unit": unit,
                            "network": item["network"],
                            "duration": item["duration"],
                            "scene": item["scene"],
                            "url": item["url_public"],
                        },
                        base_dir=self.learning,
                    )

    def run(self, inventory, review=None, *, publish=False, native=(), backfill=None):
        with file_lock(self.root / ".lock"):
            self._preflight()
            state = self._state()
            remote: dict[str, list[dict[str, Any]]] = {network: [] for network in self.accounts}
            errors = {}
            # Shorts this order names. The scheduler names none, so for it a stopped or
            # refused send follows only the limits of ``recoverable``.
            ordered = set(inventory)
            if review is not None:
                ordered &= {row["video_id"] for row in review.get("items", [])}
            for item in state["items"].values():
                try:
                    if item["status"] in {"UNCERTAIN", "SCHEDULED", "SUBMITTED"} or (
                        publish and (item["video_id"] in ordered or recoverable(item, self.now))
                    ):
                        self._advance(item, state)
                    self._sync(item, state, native)
                except (RuntimeError, OSError, ValueError, KeyError) as exc:
                    errors[item["key"]] = str(exc)
            if publish and review:
                self._prepare(inventory, review, state, remote, backfill)
                for item in state["items"].values():
                    if item["status"] != "READY" or item["video_id"] not in ordered:
                        continue
                    try:
                        self._advance(item, state)
                        self._sync(item, state, ())
                    except (RuntimeError, OSError, ValueError, KeyError) as exc:
                        errors[item["key"]] = str(exc)
            has_blocked = any(
                item["status"] in {"REJECTED", "FAILED", "UNCERTAIN", "BLOCKED_TIKTOK_AUDIT"}
                for item in state["items"].values()
            )
            return {
                "skipped": getattr(self, "skipped", {}),
                "status": "PARTIAL" if errors or has_blocked else "SOCIAL_STATUS",
                "items": [
                    {
                        "due_at_brasilia": instant(item["due_at"])
                        .astimezone(SAO_PAULO)
                        .isoformat(),
                        **{
                            key: item.get(key)
                            for key in (
                                "video_id",
                                "network",
                                "due_at",
                                "status",
                                "url_public",
                                "reason",
                            )
                        },
                    }
                    for item in state["items"].values()
                ],
                "errors": errors,
            }

    def _supersede(self, state, video_ids, networks):
        """Archive earlier items of these Shorts so they can be republished (spec 010).

        The earlier posts stay on the profile (the API cannot delete media); only the
        local record moves to ``archived`` as ``SUPERSEDED``. A send in progress blocks it.
        """
        archived = state.setdefault("archived", [])
        for key, item in list(state["items"].items()):
            if item["video_id"] not in video_ids or item["network"] not in networks:
                continue
            if item["status"] in {"UNCERTAIN", "SUBMITTED"}:
                raise ValueError(
                    f"{item['video_id']}: há um envio em andamento; aguarde antes de republicar."
                )
            archived.append(
                {
                    **item,
                    "previous_status": item["status"],
                    "status": "SUPERSEDED",
                    "superseded_at": self.now.isoformat(),
                }
            )
            del state["items"][key]

    def _prepare(self, inventory, review, state, remote, backfill=None):
        """Authorize a batch. ``backfill`` (spec 010) is the policy of the Instagram batch:
        fixed daily times, no weekly cap, a duration limit without a delivery bucket."""
        targets = self.networks
        if backfill:
            if "instagram" not in self.accounts:
                raise ValueError("O lote de Reels exige o perfil do Instagram configurado.")
            targets = ("instagram",)
        guarded = self._guarded_instagram() and "instagram" in targets
        reservations = self._instagram_reservations(state) if guarded else ()
        if guarded and backfill and (backfill.get("republish") or backfill.get("immediate")):
            raise ValueError("Cadencia RF14 nao permite republicacao ou envio imediato.")
        if backfill and backfill.get("republish"):
            self._supersede(state, {row["video_id"] for row in review["items"]}, targets)
        verified: dict[str, set[str]] = {}
        for item in state["items"].values():
            if item["status"] == "PUBLISHED":
                verified.setdefault(item["video_id"], set()).add(item["network"])
        for item in state.get("archived", []):
            if item.get("previous_status") == "PUBLISHED":
                verified.setdefault(item["video_id"], set()).add(item["network"])
        pilot = not any(done == set(targets) for done in verified.values())
        if pilot and any(item["status"] != "EXPIRED" for item in state["items"].values()):
            return
        candidates = []
        skipped = self.skipped = {}
        for row in review["items"]:
            video_id = row["video_id"]
            if video_id not in inventory or any(
                self._key(video_id, n) in state["items"] for n in targets
            ):
                continue
            source = inventory[video_id]
            if (
                row["reviewed_sha256"] != source["asset_sha256"]
                or row["audio_authorized"] is not True
            ):
                skipped[video_id] = "revisão desatualizada ou sem audio_authorized"
                continue
            if sha256_file(Path(source["asset"])) != source["asset_sha256"]:
                skipped[video_id] = "o arquivo mudou depois da revisão"
                continue
            if not row["reason"].strip() or not row["scene"].strip():
                raise ValueError("Informe a cena observada e o motivo da seleção.")
            if guarded and any(r.source_video_id == video_id for r in reservations):
                skipped[video_id] = "Reel ja consta no inventario ou fila."
                continue
            candidates.append((row, source))
        limit = 1 if pilot else (backfill["max_items"] if backfill else (14 if guarded else 7))
        slots = {}
        for network in targets:
            if guarded and network == "instagram":
                selected = plan_instagram_slots(
                    channel_id=self.channel_id,
                    account_id=self.accounts[network]["id"],
                    now=self.now,
                    reviewed_ids=[row["video_id"] for row, _ in candidates][:limit],
                    reservations=reservations,
                    inventory_complete=True,
                )
                if [row["video_id"] for row, _ in candidates[: len(selected)]] != [
                    video_id for video_id, _ in selected
                ]:
                    raise ValueError("Revisao de Reels duplicada ou nao conciliada.")
                slots[network] = [due.isoformat() for _, due in selected]
                continue
            queue = list(remote[network])
            known = {post["id"] for post in queue}
            queue.extend(
                {"status": "scheduled", "dueAt": item["due_at"]}
                for item in state["items"].values()
                if item["network"] == network
                and item.get("remote_id") not in known
                and item["status"] in {"READY", "UNCERTAIN", "SUBMITTED", "SCHEDULED"}
                and instant(item["due_at"]) > self.now
            )
            if backfill:
                slots[network] = _backfill_slots(
                    self.now, queue, limit, backfill["times"], backfill.get("immediate", False)
                )
                continue
            timing = review.get("timing", {}).get(network)
            preferred = None
            if timing:
                if not timing["evidence"].strip():
                    raise ValueError("Informe a fonte dos horários de atividade da conta.")
                parsed_time = datetime.strptime(timing["hour"], "%H:%M").time()
                preferred = (parsed_time.hour, parsed_time.minute)
            slots[network] = _slots(self.now, queue, limit, preferred, network)
        count = min(len(candidates), *(len(times) for times in slots.values()))
        if not count:
            return
        batch = (
            uuid4().hex[:20]
            if guarded
            else hashlib.sha256(self.now.isoformat().encode()).hexdigest()[:20]
        )
        directory = self.root / batch
        directory.mkdir(parents=True, exist_ok=True)
        prepared = {}
        seen = set()
        for index, (row, source) in enumerate(candidates[:count]):
            video_id = row["video_id"]
            if video_id in seen:
                raise ValueError("O Short está duplicado na revisão.")
            seen.add(video_id)
            for network in targets:
                variant = row[network]
                caption = variant["caption"].strip()
                if (
                    not caption
                    or len(caption) > {"instagram": 2200, "tiktok": 150}[network]
                    or sum(word.startswith("#") for word in caption.split()) > 5
                ):
                    raise ValueError("Legenda inválida para a rede.")
                if (
                    backfill
                    and self.delivery is None
                    and network == "instagram"
                    and "end_seconds" in variant
                ):
                    span = float(variant["end_seconds"]) - float(variant.get("start_seconds", 0))
                    if span > backfill["instagram_max_seconds"]:
                        raise ValueError(
                            f"{video_id}: o Reel tem {span:.0f} s e o envio direto aceita até "
                            f"{backfill['instagram_max_seconds']} s. Reduza com start_seconds/end_seconds."
                        )
                asset, duration = _media(
                    source["asset"], directory / f"{video_id}-{network}.mp4", variant
                )
                if (
                    backfill
                    and self.delivery is None
                    and network == "instagram"
                    and duration > backfill["instagram_max_seconds"]
                ):
                    raise ValueError(
                        f"{video_id}: o Reel tem {duration:.0f} s e o envio direto aceita até "
                        f"{backfill['instagram_max_seconds']} s. Reduza com start_seconds/end_seconds."
                    )
                key = self._key(video_id, network)
                prepared[key] = {
                    "key": key,
                    "video_id": video_id,
                    "network": network,
                    "package_id": batch,
                    "session_id": source["session_id"],
                    "candidate_id": source["candidate_id"],
                    "account": self.accounts[network]["id"],
                    "caption": caption,
                    "cover_ms": int(variant["cover_ms"]),
                    "scene": row["scene"],
                    "reason": row["reason"],
                    "asset": str(asset),
                    "asset_sha256": sha256_file(asset),
                    "source_sha256": source["asset_sha256"],
                    "duration": duration,
                    "timing_evidence": (
                        "Ordem do dono: republicar agora com a capa embutida."
                        if backfill and backfill.get("immediate")
                        else f"Ordem do dono: lote com horários fixos {', '.join(backfill['times'])} "
                        "(America/Sao_Paulo)."
                        if backfill
                        else review.get("timing", {}).get(network, {}).get("evidence")
                    ),
                    "due_at": slots[network][index],
                    "object": f"{batch}/{video_id}-{network}.mp4",
                }
        package = directory / "READY_FOR_REVIEW.json"
        write_json(
            package,
            {
                "status": "READY_FOR_REVIEW",
                "owner_order": BACKFILL_ORDER if backfill else DAILY_ORDER,
                **({"instagram_cadence_version": 1} if guarded else {}),
                "issued_at": self.now.isoformat(),
                "destination": self.destination,
                "items": prepared,
            },
        )
        digest = sha256_file(package)
        state["items"].update(
            {
                key: {**item, "package_sha256": digest, "status": "READY"}
                for key, item in prepared.items()
            }
        )
        self._save(state)
