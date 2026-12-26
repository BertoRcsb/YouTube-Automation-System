"""Read-only YouTube evidence and owner priority ledger for the daily CLI."""

from datetime import UTC, datetime

from src.application.services.daily_session_store import VIDEO_ID, DailySessionError
from src.application.services.live_priority_markers import LivePriorityMarkers


def _ledger(store):
    return LivePriorityMarkers(store.root.parent, store.channel_id)


def _pending(session_id, exc):
    return {
        "session_id": session_id,
        "status": "REVIEW_REQUIRED",
        "reason": str(exc),
        "clock_confirmed": False,
    }


async def _readback(store, reader, state, live_id=None, *, ending=False):
    if state.get("live_id") and live_id and state["live_id"] != live_id:
        raise DailySessionError("ID informado diverge da sessao.")
    exact = live_id or state.get("live_id")
    if exact and not VIDEO_ID.fullmatch(exact):
        raise DailySessionError("ID da live invalido.")
    client = await reader()
    channel = await client.get_authenticated_channel()
    if channel.youtube_channel_id != store.channel_id:
        raise DailySessionError("Canal autenticado diverge do perfil.")
    rows = await client.list_live_broadcasts(
        broadcast_id=exact, broadcast_status="completed" if ending else "active"
    )
    if len(rows) != 1:
        raise DailySessionError("Nao ha uma unica live confirmada; informe --live-id.")
    row = rows[0]
    if (
        row.get("channel_id") != store.channel_id
        or not VIDEO_ID.fullmatch(str(row.get("broadcast_id", "")))
        or (exact and row["broadcast_id"] != exact)
    ):
        raise DailySessionError("Identidade da live/canal nao confirmada no YouTube.")
    status = row.get("life_cycle_status")
    if ending:
        if status != "complete" or not row.get("actual_end"):
            raise DailySessionError("Fim real nao confirmado no YouTube.")
    elif status != "live" or row.get("actual_end"):
        raise DailySessionError("Live nao esta confirmadamente ativa.")
    if not row.get("actual_start"):
        raise DailySessionError("actualStartTime nao confirmado pelo YouTube.")
    return row


def arm(store, session_id):
    try:
        _ledger(store).arm(session_id)
        return {"status": "ARMED", "clock_confirmed": False}
    except (ValueError, OSError, RuntimeError) as exc:
        return _pending(session_id, exc)


async def bind_start(store, session_id, reader, live_id=None):
    try:
        state = store.load(session_id)
        ledger = _ledger(store)
        if state.get("ended_at"):
            raise DailySessionError("Sessao encerrada.")
        binding = ledger.binding(session_id)
        if not binding.get("armed") and not binding.get("live_id"):
            raise DailySessionError("Prepare a live antes de iniciar o relogio.")
        row = await _readback(store, reader, state, live_id or binding.get("live_id"))
        if binding.get("live_id") and binding["live_id"] != row["broadcast_id"]:
            raise DailySessionError("Live diferente do vinculo confirmado.")
        # With no explicit live ID the actual start must belong to this prepared session.
        if not (live_id or state.get("live_id") or binding.get("live_id")):
            created = datetime.fromisoformat(state["created_at"].replace("Z", "+00:00"))
            actual = datetime.fromisoformat(row["actual_start"].replace("Z", "+00:00"))
            if created.utcoffset() is None or actual.utcoffset() is None or actual < created:
                raise DailySessionError("Inicio anterior a preparacao; informe --live-id exato.")
        row = ledger.confirm_start(session_id, row["broadcast_id"], row["actual_start"])
        with store.lock(session_id):
            state = store.load(session_id)
            if state.get("live_id") not in (None, row["live_id"]):
                raise DailySessionError("ID da sessao mudou durante a verificacao.")
            state["live_id"] = row["live_id"]
            store.save(state)
        return {
            "status": "CLOCK_CONFIRMED",
            "clock_confirmed": True,
            "live_id": row["live_id"],
            "actual_start_utc": row["actual_start_utc"],
        }
    except Exception as exc:
        return _pending(
            session_id,
            exc if isinstance(exc, (ValueError, DailySessionError)) else type(exc).__name__,
        )


async def close(store, session_id, reader, live_id=None):
    try:
        ledger = _ledger(store)
        binding = ledger.binding(session_id)
        if not binding.get("live_id"):
            return {"status": "NOT_TRACKED", "clock_confirmed": False}
        row = await _readback(
            store, reader, store.load(session_id), live_id or binding["live_id"], ending=True
        )
        if row["broadcast_id"] != binding["live_id"]:
            raise DailySessionError("ID da live finalizada diverge do vinculo.")
        actual = datetime.fromisoformat(row["actual_start"].replace("Z", "+00:00"))
        if actual != datetime.fromisoformat(binding["actual_start_utc"]):
            raise DailySessionError("Inicio da live diverge da evidencia anterior.")
        ledger.confirm_end(session_id, binding["live_id"], row["actual_end"])
        return snapshot(store, session_id)
    except Exception as exc:
        return _pending(
            session_id,
            exc if isinstance(exc, (ValueError, DailySessionError)) else type(exc).__name__,
        )


def snapshot(store, session_id, *, at=None):
    try:
        ledger = _ledger(store)
        binding = ledger.binding(session_id)
        live_id = binding.get("live_id")
        if not live_id:
            return {
                "status": "ARMED" if binding.get("armed") else "NOT_TRACKED",
                "clock_confirmed": False,
            }
        return {
            "status": "DISCOVERY_PRIORITY_ONLY",
            "clock_confirmed": True,
            **binding,
            "clock": ledger.clock(session_id, live_id, at or datetime.now(UTC)),
            "priority_review_manifest": ledger.windows(session_id, live_id),
            "analysis_scope": "SEE_MEDIA_MANIFEST (Short may use bounded priority windows; long formats use full source)",
            "automatic_priority_scan": "Only verified full own-channel VOD timelines influence discovery ranking; other sources require manual review.",
        }
    except (ValueError, OSError, RuntimeError) as exc:
        return _pending(session_id, exc)


def mark(store, session_id, text, occurred_at, live_id=None):
    try:
        state = store.load(session_id)
        ledger = _ledger(store)
        binding = ledger.binding(session_id)
        exact = binding.get("live_id")
        if not exact or state.get("live_id") != exact or (live_id and live_id != exact):
            raise DailySessionError("Live exata nao confirmada; rode live iniciada --live-id.")
        if state.get("ended_at") or binding.get("actual_end_utc"):
            raise DailySessionError("A sessao ja terminou.")
        marker = ledger.mark(session_id, exact, text, occurred_at)
        return {
            "session_id": session_id,
            "status": "MARKED",
            "marker": marker,
            "clock": ledger.clock(session_id, exact, occurred_at),
        }
    except (ValueError, OSError, RuntimeError) as exc:
        return _pending(session_id, exc)
