"""RF14 Instagram planning and strict inventory reconciliation."""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

BERTO_CHANNEL = "UC6nfEaEIdeBvJzt_jTfE0Dw"
BRT = ZoneInfo("America/Sao_Paulo")


@dataclass(frozen=True)
class ReelReservation:
    """Unique reconciled item (remote + local), not a raw duplicate record."""

    identity: str
    account_id: str
    when: datetime
    source_video_id: str | None


def _week_start(day):
    return day - timedelta(days=(day.weekday() + 1) % 7)


def plan_instagram_slots(
    *,
    channel_id: str,
    account_id: str,
    now: datetime,
    reviewed_ids: Iterable[str],
    reservations: Iterable[ReelReservation],
    inventory_complete: bool = False,
    preferred: tuple[tuple[int, int], ...] = ((12, 0), (19, 0)),
) -> list[tuple[str, datetime]]:
    """Plan at most two reviewed unique Reels per BRT day and 14/week.

    The caller must reconcile active/sent local records, archives and account
    inventory, including actual send times for late sends, under its ledger
    lock. It must attest ownership, reviewed media/audio and authorization.
    An unconnected inventory cannot opt in. This is not a publish permit.
    """
    if channel_id != BERTO_CHANNEL or not account_id:
        return []
    if not inventory_complete or now.tzinfo is None:
        return []
    if len(preferred) != 2 or len(set(preferred)) != 2:
        raise ValueError("Informe dois horários distintos.")
    local = now.astimezone(BRT)
    days: Counter = Counter()
    weeks: Counter = Counter()
    occupied = set()
    already = set()
    seen = set()
    for row in reservations:
        if row.account_id != account_id:
            continue
        if not row.identity or row.identity in seen or row.when.tzinfo is None:
            raise ValueError("Inventário de Reels não conciliado.")
        seen.add(row.identity)
        when = row.when.astimezone(BRT)
        days[when.date()] += 1
        weeks[_week_start(when.date())] += 1
        occupied.add(when.replace(second=0, microsecond=0))
        if row.source_video_id:
            already.add(row.source_video_id)
    queue = [
        video_id for video_id in dict.fromkeys(reviewed_ids) if video_id and video_id not in already
    ]
    result: list[tuple[str, datetime]] = []
    for offset in range(7):
        day = local.date() + timedelta(days=offset)
        week = _week_start(day)
        for hour, minute in sorted(preferred):
            due = datetime(day.year, day.month, day.day, hour, minute, tzinfo=BRT)
            if not queue:
                return result
            if days[day] >= 2 or weeks[week] >= 14:
                break
            if due <= local + timedelta(minutes=15) or due in occupied:
                continue
            result.append((queue.pop(0), due.astimezone(UTC)))
            days[day] += 1
            weeks[week] += 1
    return result


@dataclass(frozen=True)
class InstagramInventory:
    account_id: str
    observed_at: datetime
    published_complete: bool
    scheduled_complete: bool
    pending_complete: bool
    source_identity_complete: bool
    reservations: tuple[ReelReservation, ...]


def reconcile_instagram_inventory(snapshot, *, account_id, now, state):
    """Join a fresh, complete remote inventory and persistent state under lock."""
    if not isinstance(snapshot, InstagramInventory) or (
        snapshot.account_id != account_id
        or not all(
            flag is True
            for flag in (
                snapshot.published_complete,
                snapshot.scheduled_complete,
                snapshot.pending_complete,
                snapshot.source_identity_complete,
            )
        )
        or snapshot.observed_at.tzinfo is None
        or not timedelta(0) <= now - snapshot.observed_at <= timedelta(minutes=2)
    ):
        raise ValueError("Inventario completo do Instagram indisponivel.")
    rows = {}
    for row in snapshot.reservations:
        if (
            row.account_id != account_id
            or not row.identity
            or row.identity in rows
            or row.when.tzinfo is None
        ):
            raise ValueError("Inventario remoto de Instagram nao conciliado.")
        rows[row.identity] = row
    local_keys = set()
    for item in (*state["items"].values(), *state.get("archived", ())):
        if item.get("network") != "instagram" or item.get("account") != account_id:
            continue
        status = (
            item.get("previous_status")
            if item.get("status") == "SUPERSEDED"
            else item.get("status")
        )
        remote_id = item.get("remote_id")
        if (
            status in {"CANCELLED", "EXPIRED", "FAILED", "REJECTED"}
            and not remote_id
            and not item.get("attempts")
            and not item.get("released_at")
        ):
            continue
        if status not in {
            "PUBLISHED",
            "READY",
            "SCHEDULED",
            "SUBMITTED",
            "UNCERTAIN",
            "REJECTED",
            "FAILED",
            "EXPIRED",
            "CANCELLED",
        }:
            raise ValueError("Estado local de Instagram desconhecido.")
        if status == "PUBLISHED" and (not remote_id or not item.get("published_at")):
            raise ValueError("Publicacao local sem readback do Instagram.")
        identity = remote_id or "local:" + item["key"]
        if identity in local_keys:
            raise ValueError("Reserva local de Instagram duplicada.")
        local_keys.add(identity)
        when = datetime.fromisoformat(
            item.get("published_at") or item.get("released_at") or item["due_at"]
        )
        if when.tzinfo is None or not item.get("video_id"):
            raise ValueError("Reserva local sem horario/fonte.")
        previous = rows.get(identity)
        if previous:
            if previous.source_video_id not in (None, item["video_id"]):
                raise ValueError("Fonte remota diverge da reserva local.")
            if status == "PUBLISHED" and previous.when != when:
                raise ValueError("Horario remoto diverge do readback local.")
            rows[identity] = ReelReservation(identity, account_id, previous.when, item["video_id"])
        elif status == "PUBLISHED" or remote_id and remote_id.startswith("media:"):
            raise ValueError("Publicacao local ausente no inventario remoto completo.")
        else:
            rows[identity] = ReelReservation(identity, account_id, when, item["video_id"])
    # The provider's completeness flag is only an attestation. A matching
    # local record may resolve a remote source, but any remaining unknown
    # source makes deduplication impossible.
    if any(
        not isinstance(row.source_video_id, str) or not row.source_video_id.strip()
        for row in rows.values()
    ):
        raise ValueError("Fonte de Reel desconhecida no inventario conciliado.")
    return tuple(rows.values())


def verify_instagram_send(item, *, now, reservations):
    """Re-check actual local day before container creation and publication."""
    own_identity = item.get("remote_id") or "local:" + item["key"]
    due = datetime.fromisoformat(item["due_at"]).astimezone(BRT)
    actual = now.astimezone(BRT)
    if due.date() != actual.date():
        raise ValueError("Reserva de Reel vencida; nova revisao e data necessarias.")
    other = [r for r in reservations if r.identity != own_identity]
    if any(r.source_video_id == item["video_id"] for r in other):
        raise ValueError("Reel ja consta no inventario ou fila.")
    day_count = sum(r.when.astimezone(BRT).date() == actual.date() for r in other)
    week_count = sum(
        _week_start(r.when.astimezone(BRT).date()) == _week_start(actual.date()) for r in other
    )
    if day_count >= 2 or week_count >= 14:
        raise ValueError("Limite de Reels atingido para a data/semana.")
