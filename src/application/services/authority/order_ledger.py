"""Single emission point for `MasterAuthorization` (P0.1 fix).

Before this module existed, `src/interfaces/cli/live_session_commands.py`
built its own `OwnerOrder` from the same CLI arguments it was about to write,
hashed it, and wrapped the hash in a `MasterAuthorization` -- in the same
function, with nothing else involved. `require_master_authorization`
(`write_barrier.py`) only ever checked the Python type, so that
self-constructed authorization was accepted every time. Nothing stopped the
system from approving its own write.

`OrderLedger` closes that specific hole: it is the only place in this
codebase that may legitimately mint a `MasterAuthorization`
(`register`/`authorization_for`), and `PublicationGateway.apply` -- the one
real write surface -- re-checks every authorization against the persisted
record here (channel, operation, expiry, finalization) before touching the
YouTube API. Registering a new order requires a session that already exists
and a package file that already exists on disk; `apply`/`publish` load the
package from that same file and compare its hash to the one recorded here,
so a package edited after the order was issued is rejected.

Honest limit: this is append-only local JSON, not a cryptographic signature.
Any process with filesystem access to this machine could call `register()`
directly, exactly like the owner's real CLI does. What this closes is the
self-approval shape the ordem executiva flagged -- a single function
fabricating its own approval for its own write -- not local-host compromise.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from src.application.services.write_barrier import MasterAuthorization
from src.domain.value_objects.owner_order import OwnerOrder, normalize_and_hash
from src.infrastructure import file_locks

_ORDER_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")

#: Default lifetime of a registered order. Long enough to cover a real
#: apply/publish session (including retries after a transient failure),
#: short enough that a forgotten order cannot be replayed days later.
DEFAULT_TTL = timedelta(hours=2)

# OwnerOrder.operations (domain vocabulary: research/metadata/thumbnail/
# schedule/publish) -> the PublicationIntent.operation values each one may
# authorize at the gateway (application vocabulary: upload_private/
# update_metadata/set_thumbnail/schedule_publish). Kept here, not in
# owner_order.py, because this mapping is specifically about what the
# ledger will let through the gateway, not about OwnerOrder's own shape.
_OPERATION_MAP: dict[str, set[str]] = {
    "metadata": {"update_metadata"},
    "thumbnail": {"set_thumbnail"},
    "publish": {"upload_private"},
    "schedule": {"schedule_publish"},
    "set_privacy": {"set_privacy"},
    "add_to_playlist": {"add_to_playlist"},
    "studio_extras": {"studio_extras"},
    "channel_branding": {"update_channel_branding"},
}


class OrderLedgerError(RuntimeError):
    """Raised when an order cannot be registered, matched, or consumed."""


@dataclass
class OrderLedger:
    """Append-only registry of owner-issued orders, one JSON file per order_id."""

    root: Path = field(
        default_factory=lambda: Path(os.getenv("STORAGE_PATH", "storage")) / "authority" / "orders"
    )

    def _path(self, order_id: str) -> Path:
        if not _ORDER_ID.fullmatch(order_id):
            raise OrderLedgerError("order_id must be a safe path component")
        return self.root / f"{order_id}.json"

    def register(
        self,
        order_id: str,
        order: OwnerOrder,
        *,
        package_path: str,
        payload_sha256: str,
        ttl: timedelta = DEFAULT_TTL,
    ) -> MasterAuthorization:
        """Record a new owner order and mint its authorization token.

        Raises if `order_id` is already registered -- registration never
        overwrites. `payload_sha256` must be the SHA-256 of `package_path`'s
        current bytes, computed by the caller from the exact file the owner
        reviewed; `apply`/`publish` re-verify this hash before using the
        package, so editing the file after the order was issued invalidates
        it rather than silently authorizing the edit.
        """
        path = self._path(order_id)
        if not re.fullmatch(r"[0-9a-f]{64}", payload_sha256):
            raise OrderLedgerError("payload_sha256 must be a SHA-256 hex digest")
        if ttl <= timedelta(0):
            raise OrderLedgerError("ttl must be positive")
        package = Path(package_path)
        if not package.is_file():
            raise OrderLedgerError("package_path must identify an existing file")
        import hashlib

        if hashlib.sha256(package.read_bytes()).hexdigest() != payload_sha256:
            raise OrderLedgerError("payload_sha256 does not match package_path bytes")
        if self._allowed_operations_for(order) == set():
            raise OrderLedgerError(
                f"order operations {sorted(order.operations)} authorize no known gateway operation"
            )

        _, owner_order_hash = normalize_and_hash(order)
        issued_at = order.issued_at
        record: dict[str, Any] = {
            "order_id": order_id,
            "owner_order_hash": owner_order_hash,
            "channel_id": order.channel_id,
            "target": order.target,
            "operations": sorted(order.operations),
            "playlist_id": order.playlist_id,
            "package_path": package_path,
            "payload_sha256": payload_sha256,
            "issued_at": issued_at.isoformat(),
            "expires_at": (issued_at + ttl).isoformat(),
            "finalized_at": None,
            "editorial_exceptions": [],
        }
        # Hold a process-wide lock across the exists-check + write so two
        # concurrent `register()` calls for the same order_id cannot both
        # pass the check before either writes (the second would otherwise
        # silently overwrite the first instead of raising "already
        # registered" -- a narrow but real TOCTOU gap on the append-only
        # guarantee this ledger exists to provide).
        with self._locked():
            if path.exists():
                raise OrderLedgerError(f"order_id already registered: {order_id}")
            self._write(order_id, record)
        return MasterAuthorization(owner_order_hash=owner_order_hash, granted_at=issued_at)

    def authorization_for(self, order_id: str) -> MasterAuthorization:
        """Re-hydrate the authorization token for an already-registered order.

        `apply`/`publish` call this instead of constructing
        `MasterAuthorization` themselves -- this module is the only place
        that type is built from real data (see
        `tests/unit/test_order_ledger_authority.py`).
        """
        record = self._load(order_id)
        return MasterAuthorization(
            owner_order_hash=record["owner_order_hash"],
            granted_at=datetime.fromisoformat(record["issued_at"]),
        )

    def load_package(self, order_id: str) -> tuple[dict[str, Any], str]:
        """Load the order's record and verify its package file is unchanged.

        Returns `(record, package_json_text)`. Raises if the file has moved,
        is missing, or no longer hashes to what was recorded at `register`
        time.
        """
        import hashlib

        record = self._load(order_id)
        package_path = Path(record["package_path"])
        if not package_path.is_file():
            raise OrderLedgerError(
                f"package file for order {order_id} no longer exists: {package_path}"
            )
        raw = package_path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != record["payload_sha256"]:
            raise OrderLedgerError(
                f"package file for order {order_id} changed since the order was issued; "
                "re-register a new order against the current package"
            )
        return record, raw.decode("utf-8")

    def grant_editorial_exception(self, order_id: str, exception: str) -> None:
        """Record an owner-granted editorial exception on an open order.

        Only editorial gates (score thresholds, title length, perceptual QC,
        tag budget) may consult this list, and only by explicit owner
        request. Technical gates -- channel identity, OAuth scope, hash
        integrity, idempotency, readback, platform limits -- never consult
        it; nothing here can waive them.
        """
        if not isinstance(exception, str) or not exception.strip():
            raise OrderLedgerError("editorial exception must be an explicit non-empty label")
        with self._locked():
            record = self._load(order_id)
            if record["finalized_at"] is not None:
                raise OrderLedgerError(f"order already finalized: {order_id}")
            exceptions = set(record["editorial_exceptions"]) | {exception.strip()}
            record["editorial_exceptions"] = sorted(exceptions)
            self._write(order_id, record)

    def editorial_exceptions(self, order_id: str) -> frozenset[str]:
        return frozenset(self._load(order_id)["editorial_exceptions"])

    def check(
        self,
        authorization: MasterAuthorization,
        *,
        channel_id: str,
        operation: str,
        target: str | None = None,
    ) -> dict[str, Any]:
        """Validate `authorization` against the ledger for one gateway write.

        Called by `PublicationGateway.apply` on every gated call. Does not
        finalize the order -- one CLI command (`apply`/`publish`) commonly
        needs several writes (metadata then thumbnail, or upload then
        thumbnail) under the same authorization. Raises `OrderLedgerError` on
        any mismatch, expiry, or an already-finalized order.
        """
        with self._locked():
            return self._check_locked(
                authorization, channel_id=channel_id, operation=operation, target=target
            )

    def _check_locked(
        self,
        authorization: MasterAuthorization,
        *,
        channel_id: str,
        operation: str,
        target: str | None = None,
    ) -> dict[str, Any]:
        record = self._find_by_hash(authorization.owner_order_hash)
        if record is None:
            raise OrderLedgerError(
                "no registered order matches this authorization; MasterAuthorization "
                "must be minted by OrderLedger.register()/authorization_for()"
            )
        if record["finalized_at"] is not None:
            raise OrderLedgerError(
                f"order already finalized and cannot be reused: {record['order_id']}"
            )
        if datetime.fromisoformat(record["expires_at"]) <= datetime.now(UTC):
            raise OrderLedgerError(f"order expired: {record['order_id']}")
        if record["channel_id"] != channel_id:
            raise OrderLedgerError(
                f"order {record['order_id']} authorizes channel {record['channel_id']}, not {channel_id}"
            )
        if (
            target is not None
            and record["target"] != "next_live_once"
            and record["target"] != target
        ):
            raise OrderLedgerError(
                f"order {record['order_id']} authorizes target {record['target']}, not {target}"
            )
        # Recheck package bytes at the write boundary, including resumed or
        # multi-step gateway calls.
        self.load_package(record["order_id"])
        allowed = self._allowed_gateway_operations(record)
        if operation not in allowed:
            raise OrderLedgerError(
                f"order {record['order_id']} does not authorize gateway operation "
                f"'{operation}' (its owner operations {record['operations']} allow {sorted(allowed)})"
            )
        return record

    def finalize(self, order_id: str) -> None:
        """Mark an order consumed. The CLI command that completed every
        write it needed under this order calls this once, at the end, so the
        order cannot be replayed for a later, unrelated write."""
        with self._locked():
            record = self._load(order_id)
            if record["finalized_at"] is not None:
                return
            record["finalized_at"] = datetime.now(UTC).isoformat()
            self._write(order_id, record)

    @staticmethod
    def _allowed_operations_for(order: OwnerOrder) -> set[str]:
        allowed: set[str] = set()
        for op in order.operations:
            allowed |= _OPERATION_MAP.get(op, set())
        return allowed

    @staticmethod
    def _allowed_gateway_operations(record: dict[str, Any]) -> set[str]:
        allowed: set[str] = set()
        for op in record["operations"]:
            allowed |= _OPERATION_MAP.get(op, set())
        return allowed

    @contextmanager
    def _locked(self):
        self.root.mkdir(parents=True, exist_ok=True)
        lock_path = self.root / ".register.lock"
        with open(lock_path, "a") as handle, file_locks.locked(handle):
            yield

    def _load(self, order_id: str) -> dict[str, Any]:
        path = self._path(order_id)
        if not path.is_file():
            raise OrderLedgerError(f"order not found: {order_id}")
        record = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(record, dict):
            raise OrderLedgerError(f"stored order is not an object: {order_id}")
        return record

    def _find_by_hash(self, owner_order_hash: str) -> dict[str, Any] | None:
        if not self.root.is_dir():
            return None
        for path in sorted(self.root.glob("*.json")):
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                continue
            if not isinstance(record, dict):
                raise OrderLedgerError(f"stored order is not an object: {path.name}")
            if record.get("owner_order_hash") == owner_order_hash:
                return record
        return None

    def _write(self, order_id: str, record: dict[str, Any]) -> None:
        path = self._path(order_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(record, indent=2, sort_keys=True, ensure_ascii=False)
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=path.parent, delete=False
        ) as handle:
            handle.write(payload)
            temp = Path(handle.name)
        temp.replace(path)


__all__ = ["OrderLedger", "OrderLedgerError", "DEFAULT_TTL"]
