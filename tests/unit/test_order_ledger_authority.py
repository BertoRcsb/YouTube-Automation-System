"""P0.1 gate: `OrderLedger` is the only legitimate source of a
`MasterAuthorization` the real write surface will accept, and that claim is
checked two ways here -- at the unit level (register/check/finalize
semantics) and at the AST level (no other production module constructs
`MasterAuthorization` or wires `PublicationGateway` without an
`order_ledger=`).
"""

from __future__ import annotations

import ast
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from src.application.services.authority.order_ledger import OrderLedger, OrderLedgerError
from src.application.services.write_barrier import MasterAuthorization
from src.domain.value_objects.owner_order import OwnerOrder

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC = REPO_ROOT / "src"

# Legacy, never-wired-to-a-real-write-path module (see its own docstring:
# "Legacy entrypoints ... are NOT migrated here yet"). Documented exception,
# same shape as KNOWN_BYPASS_SCRIPTS in test_remote_surface_architecture.py.
ALLOWED_MASTER_AUTHORIZATION_CONSTRUCTORS = {
    "src/application/services/write_barrier.py",
    "src/application/services/authority/order_ledger.py",
}


def _order(channel_id: str = "chan1", target: str = "vid12345678", **overrides) -> OwnerOrder:
    base = {
        "channel_id": channel_id,
        "target": target,
        "operations": frozenset({"metadata", "thumbnail"}),
        "selection_policy": "all_strong",
        "schedule_slots": (),
        "cost_policy": "standard",
        "algorithm_versions": {},
        "issued_at": datetime.now(UTC),
    }
    base.update(overrides)
    return OwnerOrder(**base)


def test_register_mints_an_authorization_the_check_accepts(tmp_path):
    ledger = OrderLedger(root=tmp_path)
    package = tmp_path / "pkg.json"
    package.write_text('{"title": "t"}')
    import hashlib

    auth = ledger.register(
        "order-1",
        _order(),
        package_path=str(package),
        payload_sha256=hashlib.sha256(package.read_bytes()).hexdigest(),
    )
    record = ledger.check(auth, channel_id="chan1", operation="update_metadata")
    assert record["order_id"] == "order-1"


def test_check_rejects_a_hand_built_authorization_with_no_backing_order(tmp_path):
    """The exact shape of the original bug: construct a `MasterAuthorization`
    with an invented hash and try to use it. `isinstance` alone would accept
    this; the ledger must not."""
    ledger = OrderLedger(root=tmp_path)
    fabricated = MasterAuthorization(
        owner_order_hash="not-a-real-order", granted_at=datetime.now(UTC)
    )
    with pytest.raises(OrderLedgerError, match="no registered order"):
        ledger.check(fabricated, channel_id="chan1", operation="update_metadata")


def test_register_is_append_only_same_order_id_twice_fails(tmp_path):
    ledger = OrderLedger(root=tmp_path)
    package = tmp_path / "pkg.json"
    package.write_text('{"title": "t"}')
    import hashlib

    sha = hashlib.sha256(package.read_bytes()).hexdigest()
    ledger.register("order-1", _order(), package_path=str(package), payload_sha256=sha)
    with pytest.raises(OrderLedgerError, match="already registered"):
        ledger.register("order-1", _order(), package_path=str(package), payload_sha256=sha)


def test_check_rejects_wrong_channel(tmp_path):
    ledger = OrderLedger(root=tmp_path)
    package = tmp_path / "pkg.json"
    package.write_text('{"title": "t"}')
    import hashlib

    auth = ledger.register(
        "order-1",
        _order(channel_id="chan1"),
        package_path=str(package),
        payload_sha256=hashlib.sha256(package.read_bytes()).hexdigest(),
    )
    with pytest.raises(OrderLedgerError, match="authorizes channel chan1"):
        ledger.check(auth, channel_id="chan2", operation="update_metadata")


def test_check_binds_concrete_destination_and_revalidates_package(tmp_path):
    import hashlib

    ledger = OrderLedger(root=tmp_path)
    package = tmp_path / "pkg.json"
    package.write_text('{"title":"reviewed"}')
    auth = ledger.register(
        "order-1",
        _order(target="video-A"),
        package_path=str(package),
        payload_sha256=hashlib.sha256(package.read_bytes()).hexdigest(),
    )
    ledger.check(auth, channel_id="chan1", operation="update_metadata", target="video-A")
    with pytest.raises(OrderLedgerError, match="target"):
        ledger.check(auth, channel_id="chan1", operation="update_metadata", target="video-B")
    package.write_text('{"title":"changed"}')
    with pytest.raises(OrderLedgerError, match="changed since"):
        ledger.check(auth, channel_id="chan1", operation="update_metadata", target="video-A")


def test_editorial_exception_rejects_blank_and_keeps_explicit_labels(tmp_path):
    import hashlib

    ledger = OrderLedger(root=tmp_path)
    package = tmp_path / "pkg.json"
    package.write_text("{}")
    ledger.register(
        "order-1",
        _order(),
        package_path=str(package),
        payload_sha256=hashlib.sha256(package.read_bytes()).hexdigest(),
    )
    with pytest.raises(OrderLedgerError, match="explicit"):
        ledger.grant_editorial_exception("order-1", "  ")
    ledger.grant_editorial_exception("order-1", "explicit_title_length_exception")
    assert ledger.editorial_exceptions("order-1") == frozenset({"explicit_title_length_exception"})


def test_check_rejects_operation_not_authorized_by_the_order(tmp_path):
    ledger = OrderLedger(root=tmp_path)
    package = tmp_path / "pkg.json"
    package.write_text('{"title": "t"}')
    import hashlib

    auth = ledger.register(
        "order-1",
        _order(operations=frozenset({"metadata"})),
        package_path=str(package),
        payload_sha256=hashlib.sha256(package.read_bytes()).hexdigest(),
    )
    with pytest.raises(OrderLedgerError, match="does not authorize"):
        ledger.check(auth, channel_id="chan1", operation="upload_private")


def test_check_rejects_expired_order(tmp_path):
    ledger = OrderLedger(root=tmp_path)
    package = tmp_path / "pkg.json"
    package.write_text('{"title": "t"}')
    import hashlib

    stale_order = _order(issued_at=datetime.now(UTC) - timedelta(hours=10))
    auth = ledger.register(
        "order-1",
        stale_order,
        package_path=str(package),
        payload_sha256=hashlib.sha256(package.read_bytes()).hexdigest(),
        ttl=timedelta(hours=2),
    )
    with pytest.raises(OrderLedgerError, match="expired"):
        ledger.check(auth, channel_id="chan1", operation="update_metadata")


def test_finalize_is_idempotent_and_blocks_reuse(tmp_path):
    ledger = OrderLedger(root=tmp_path)
    package = tmp_path / "pkg.json"
    package.write_text('{"title": "t"}')
    import hashlib

    auth = ledger.register(
        "order-1",
        _order(),
        package_path=str(package),
        payload_sha256=hashlib.sha256(package.read_bytes()).hexdigest(),
    )
    ledger.finalize("order-1")
    ledger.finalize("order-1")  # idempotent, no error
    with pytest.raises(OrderLedgerError, match="already finalized"):
        ledger.check(auth, channel_id="chan1", operation="update_metadata")


def test_load_package_rejects_a_file_changed_after_registration(tmp_path):
    ledger = OrderLedger(root=tmp_path)
    package = tmp_path / "pkg.json"
    package.write_text('{"title": "reviewed"}')
    import hashlib

    ledger.register(
        "order-1",
        _order(),
        package_path=str(package),
        payload_sha256=hashlib.sha256(package.read_bytes()).hexdigest(),
    )
    package.write_text('{"title": "tampered"}')
    with pytest.raises(OrderLedgerError, match="changed since"):
        ledger.load_package("order-1")


def test_order_id_rejects_path_traversal(tmp_path):
    ledger = OrderLedger(root=tmp_path)
    for hostile in ("../../etc/passwd", "a/b", "/abs/path", ""):
        with pytest.raises(OrderLedgerError, match="safe path component"):
            ledger._path(hostile)


def test_concurrent_register_for_the_same_order_id_has_exactly_one_winner(tmp_path):
    """Adversarial check for P0.1's append-only guarantee: without a lock,
    two processes racing to register the same order_id could both pass the
    exists-check and the second would silently overwrite the first instead
    of being rejected. 20 threads, exactly one must win."""
    import hashlib

    package = tmp_path / "pkg.json"
    package.write_text("{}")
    sha = hashlib.sha256(package.read_bytes()).hexdigest()
    results: list[str] = []
    lock = threading.Lock()

    def worker() -> None:
        ledger = OrderLedger(root=tmp_path)
        try:
            ledger.register("race-order", _order(), package_path=str(package), payload_sha256=sha)
            outcome = "ok"
        except OrderLedgerError:
            outcome = "rejected"
        with lock:
            results.append(outcome)

    threads = [threading.Thread(target=worker) for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert results.count("ok") == 1, f"exactly one registration must win, got: {results}"
    assert results.count("rejected") == 19


def test_editorial_exception_never_implicitly_waives_a_technical_gate(tmp_path):
    """`grant_editorial_exception` only ever appends a label the caller must
    explicitly check; it must not touch anything `check()` validates."""
    ledger = OrderLedger(root=tmp_path)
    package = tmp_path / "pkg.json"
    package.write_text('{"title": "t"}')
    import hashlib

    auth = ledger.register(
        "order-1",
        _order(),
        package_path=str(package),
        payload_sha256=hashlib.sha256(package.read_bytes()).hexdigest(),
    )
    ledger.grant_editorial_exception("order-1", "seo_score_below_85")
    assert ledger.editorial_exceptions("order-1") == frozenset({"seo_score_below_85"})
    # channel/operation/expiry enforcement is unchanged by the exception
    ledger.check(auth, channel_id="chan1", operation="update_metadata")
    with pytest.raises(OrderLedgerError):
        ledger.check(auth, channel_id="other_chan", operation="update_metadata")


# --- AST architecture guard -------------------------------------------------


def _production_py_files():
    for path in SRC.rglob("*.py"):
        if "__pycache__" in path.parts:
            continue
        yield path


def test_master_authorization_constructed_only_in_the_ledger():
    offenders = []
    for path in _production_py_files():
        rel = path.relative_to(REPO_ROOT).as_posix()
        if rel in ALLOWED_MASTER_AUTHORIZATION_CONSTRUCTORS:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "MasterAuthorization"
            ):
                offenders.append(rel)
    assert not offenders, (
        f"MasterAuthorization constructed outside the order ledger: {offenders}. "
        "Mint it via OrderLedger.register()/authorization_for() instead -- "
        "constructing it directly is exactly the self-authorization shape P0.1 closed."
    )


def test_live_session_commands_always_wires_the_gateway_to_the_ledger():
    """`PublicationGateway(...)` at the one real write call site
    (`live_session_commands.py`) must always pass `order_ledger=`; a call
    without it would accept a `MasterAuthorization` unconditionally again."""
    path = SRC / "interfaces" / "cli" / "live_session_commands.py"
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "PublicationGateway"
    ]
    assert calls, (
        "expected at least one PublicationGateway(...) construction in live_session_commands.py"
    )
    for call in calls:
        keyword_names = {kw.arg for kw in call.keywords}
        assert "order_ledger" in keyword_names, (
            "PublicationGateway constructed without order_ledger= in live_session_commands.py "
            f"at line {call.lineno}"
        )
