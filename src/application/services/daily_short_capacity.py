"""Spec 033: durable local Short selection quota per account and BRT day.
A local claim is not remote reconciliation or authorization to publish.
"""

import hashlib
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path

from src.application.services.daily_session_store import SAO_PAULO, file_lock, read_json
from src.application.services.learning.ledger_store import write_json_atomic

BERTO_EDITORIAL_CHANNEL_ID = "UC6nfEaEIdeBvJzt_jTfE0Dw"


def _instant(value):
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("Data de reserva sem fuso.")
    return stamp


def _day(value):
    return _instant(value).astimezone(SAO_PAULO).date().isoformat()


def _blocked(session_id, reason):
    return {"session_id": session_id, "status": reason, "formats": {}}


def _shorts(session):
    return {
        key: row
        for key, row in (session.get("candidates") or {}).items()
        if row.get("kind") == "shorts"
    }


def _remote(row):
    result = row.get("result") or {}
    release = row.get("release") or {}
    return bool(
        row.get("order_id")
        or row.get("existing_video_id")
        or row.get("video_id")
        or result.get("video_id")
        or release.get("video_id")
        or any(
            record.get("status")
            in {"VERIFIED", "PUBLISHED", "SCHEDULED", "PRIVATE", "PENDING_PROCESSING"}
            for record in (row, result, release)
        )
        or release.get("publish_at")
        or result.get("publish_at")
    )


def _owner_segments(session):
    return deepcopy((session.get("context") or {}).get("owner_segments") or [])


def _artifact(store, session_id, row):
    """Verify both the identity of the local path and its current content."""
    try:
        path = Path(row["video_path"])
        directory = store.directory(session_id) if hasattr(store, "directory") else Path(store.root)
        resolved = path.resolve(strict=True)
        if not resolved.is_relative_to(Path(directory).resolve()) or not resolved.is_file():
            return None
        digest = hashlib.sha256()
        with resolved.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        if digest.hexdigest() == row["video_sha256"]:
            return {"video_path": str(resolved), "video_sha256": digest.hexdigest()}
    except (KeyError, OSError, RuntimeError, TypeError, ValueError):
        pass
    return None


def _queue_days(row):
    """Prefer explicit schedule/publication/receipt dates, never the source live for remote work."""
    release = row.get("release") or {}
    result = row.get("result") or {}
    receipts = [record.get("receipt") or {} for record in (row, release, result)]
    dates = set()
    for record in (row, release, result, *receipts):
        for key in (
            "publish_at",
            "published_at",
            "scheduled_publish_at_utc",
            "verified_at",
            "receipt_at",
            "released_at",
        ):
            if record.get(key):
                dates.add(_day(record[key]))
    for receipt in receipts:
        if receipt.get("at"):
            dates.add(_day(receipt["at"]))
    return dates


def prepare_one_daily_short(workflow, session_id, *, sources=(), reopen=False, now=None):
    """Claim before rendering; serialize same-account selections across sessions."""
    return _prepare_reserved_short(
        workflow.store,
        session_id,
        lambda: workflow.prepare_media(
            session_id,
            kinds=("shorts",),
            sources=sources,
            required_studio=(),
            shorts_limit=1,
            **({"reopen": True} if reopen else {}),
        ),
        reopen=reopen,
        now=now,
    )


def reserve_imported_short(store, session_id, import_prepared):
    """Reserve a manually edited candidate using exactly the daily selection guard.

    Callback performs actual local import under the session lock; no remote action.
    Existing/uncertain reservations must be reconciled, not overwritten.
    """
    return _prepare_reserved_short(store, session_id, import_prepared, reopen=False, now=None)


def _prepare_reserved_short(store, session_id, prepare, *, reopen, now):
    channel = store.load(session_id)["channel_id"]
    if channel != BERTO_EDITORIAL_CHANNEL_ID or getattr(store, "channel_id", channel) != channel:
        raise ValueError("Canal da reserva diaria nao corresponde.")
    root = Path(store.root)
    path = root / ".daily-short-capacity.json"
    with file_lock(root / ".daily-short-capacity.lock"):
        stamp = now if now is not None else datetime.now(UTC)
        day = _day(stamp.isoformat())
        ledger = read_json(path) if path.exists() else {"version": 1, "channels": {}}
        if not isinstance(ledger, dict) or ledger.get("version") != 1:
            raise ValueError("Ledger diario invalido.")
        channels = ledger.get("channels")
        if not isinstance(channels, dict):
            raise ValueError("Ledger diario invalido.")
        claims = channels.setdefault(channel, {})
        if not isinstance(claims, dict):
            raise ValueError("Reservas diarias invalidas.")
        observations = ledger.setdefault("last_observed_at", {})
        if not isinstance(observations, dict):
            raise ValueError("Observacoes diarias invalidas.")
        previous = [row["claimed_at"] for row in claims.values()]
        if observations.get(channel):
            previous.append(observations[channel])
        if any(stamp < _instant(value) for value in previous):
            return _blocked(session_id, "RELOGIO_REQUER_RECONCILIACAO")
        observations[channel] = stamp.isoformat()
        write_json_atomic(path, ledger)
        session = store.load(session_id)
        owner_segments = _owner_segments(session)
        existing = _shorts(session)
        if len(owner_segments) > 1:
            return _blocked(session_id, "APENAS_UM_TRECHO_DO_DONO")
        own = [(key, row) for key, row in claims.items() if row["session_id"] == session_id]
        if len(own) > 1:
            raise ValueError("Multiplas reservas da mesma sessao.")
        if own:
            day, claim = own[0]
            key = claim.get("candidate_id")
            if claim.get("uncertain") or not key:
                # An existing keyless claim may be left by an interrupted preparation.
                # Local candidate absence is not proof that no side effects occurred.
                claim["uncertain"] = True
                write_json_atomic(path, ledger)
                return _blocked(session_id, "RESERVA_REQUER_RECONCILIACAO")
            if key:
                row = existing.get(key)
                if (
                    set(existing) != {key}
                    or not row
                    or _remote(row)
                    or _artifact(store, session_id, row)
                    != {
                        "video_path": claim.get("video_path"),
                        "video_sha256": claim.get("video_sha256"),
                    }
                ):
                    return _blocked(session_id, "RESERVA_REQUER_RECONCILIACAO")
                changed = owner_segments != claim.get("owner_segments")
                review = row.get("report", {}).get("status", "REVIEW_REQUIRED")
                if reopen and review == "REVIEW_REQUIRED" and not _remote(row):
                    # Preserve the old claim and mark uncertain across rerenders and crashes.
                    claim["uncertain"] = True
                    write_json_atomic(path, ledger)
                elif changed:
                    return _blocked(session_id, "TRECHO_DO_DONO_REQUER_REABERTURA")
                else:
                    result = deepcopy(claim["result"])
                    result["formats"]["shorts"]["status"] = review
                    return result
        elif existing:
            # A pre-ledger Short is not evidence that it is safe to create another.
            return _blocked(session_id, "FILA_LOCAL_REQUER_RECONCILIACAO")
        elif day in claims:
            return _blocked(session_id, "LIMITE_DIARIO_SHORT")
        else:
            others = store.all()
            sessions_by_id = {other.get("session_id"): other for other in others}
            # An unresolved claim cannot silently expire at the next BRT midnight.
            for prior in claims.values():
                candidate_id = prior.get("candidate_id")
                previous_session = sessions_by_id.get(prior["session_id"])
                if (
                    prior.get("uncertain")
                    or not candidate_id
                    or previous_session is None
                    or candidate_id not in _shorts(previous_session)
                ):
                    return _blocked(session_id, "RESERVA_REQUER_RECONCILIACAO")
            for other in others:
                if other.get("session_id") == session_id:
                    continue
                for key, row in _shorts(other).items():
                    try:
                        dates = _queue_days(row)
                    except (AttributeError, TypeError, ValueError):
                        return _blocked(session_id, "FILA_LOCAL_REQUER_RECONCILIACAO")
                    if day in dates:
                        return _blocked(session_id, "LIMITE_DIARIO_SHORT")
                    if dates:
                        continue
                    # The date of an existing upload is unknown unless it has a receipt.
                    # Known local claims are dated by selection (not by end of the live).
                    if _remote(row):
                        return _blocked(session_id, "FILA_LOCAL_REQUER_RECONCILIACAO")
                    known_days = [
                        d
                        for d, c in claims.items()
                        if c["session_id"] == other.get("session_id")
                        and c.get("candidate_id") == key
                        and not c.get("uncertain")
                    ]
                    if not known_days:
                        return _blocked(session_id, "FILA_LOCAL_REQUER_RECONCILIACAO")
                    if day in known_days:
                        return _blocked(session_id, "LIMITE_DIARIO_SHORT")
            claim = claims[day] = {"session_id": session_id, "claimed_at": stamp.isoformat()}
            write_json_atomic(path, ledger)
        result = prepare()
        outcome = (result.get("formats") or {}).get("shorts") or {}
        selected = outcome.get("candidates") or []
        refreshed = store.load(session_id)
        remaining = _shorts(refreshed)
        if _owner_segments(refreshed) != owner_segments:
            claim["uncertain"] = True
            write_json_atomic(path, ledger)
            return _blocked(session_id, "RESERVA_REQUER_RECONCILIACAO")
        if outcome.get("status") == "SEM_TRECHOS_ELEGÍVEIS" and not selected:
            if remaining or claim.get("candidate_id"):
                claim["uncertain"] = True
                write_json_atomic(path, ledger)
                return _blocked(session_id, "RESERVA_REQUER_RECONCILIACAO")
            del claims[day]
            write_json_atomic(path, ledger)
        elif len(selected) == 1:
            key = selected[0].get("candidate_id")
            row = remaining.get(key)
            artifact = _artifact(store, session_id, row) if row and not _remote(row) else None
            if set(remaining) == {key} and artifact:
                claim.update(
                    candidate_id=key, owner_segments=owner_segments, result=result, **artifact
                )
                claim.pop("uncertain", None)
                write_json_atomic(path, ledger)
            else:
                claim["uncertain"] = True
                write_json_atomic(path, ledger)
                return _blocked(session_id, "SHORT_SELECTION_UNVERIFIED")
        elif outcome.get("status") == "READY_FOR_REVIEW" or len(selected) > 1 or remaining:
            claim["uncertain"] = True
            write_json_atomic(path, ledger)
            return _blocked(session_id, "SHORT_SELECTION_UNVERIFIED")
        return result
