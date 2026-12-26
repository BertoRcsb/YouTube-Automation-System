"""Gateway, intent and ledger rules for the channel_branding write (spec 007 T18)."""

from __future__ import annotations

import copy
import hashlib
from datetime import UTC, datetime

import pytest

from src.application.services.authority.order_ledger import OrderLedger, OrderLedgerError
from src.application.services.publication.publication_gateway import (
    PublicationGateway,
    PublicationGatewayError,
)
from src.application.services.write_barrier import MasterAuthorization
from src.domain.value_objects.channel_keywords import parse_keywords
from src.domain.value_objects.owner_order import OwnerOrder
from src.domain.value_objects.publication_intent import (
    InvalidPublicationIntentError,
    InvalidPublicationReceiptError,
    PublicationIntent,
    PublicationReceipt,
)

CHANNEL = "UCtest_channel_000000000"
NEW = {
    "keywords": ["arma reforger ps5", "milsim"],
    "description": "BertoRCSBPlays | novo texto",
    "default_language": "pt-BR",
}


class FakeChannelApi:
    """In-memory channel; `mode` shapes how a write reads back."""

    def __init__(self, *, mode: str = "ok", channel_id: str = CHANNEL):
        self.channel_id = channel_id
        self.mode = mode
        self.state = {
            "keywords": [],
            "description": "texto antigo",
            "default_language": "en",
            "trailer": "TRAILER12345",
        }
        self.writes: list[dict] = []
        self.restores: list[dict] = []
        self.keywords_raw = ""
        self.read_fails_after_write = False

    def authenticated_channel_id(self) -> str:
        return self.channel_id

    def get_channel_branding(self) -> dict:
        if self.read_fails_after_write and self.writes:
            raise RuntimeError("readback exploded")
        return {
            "channel_id": self.channel_id,
            **copy.deepcopy(self.state),
            "keywords_raw": self.keywords_raw,
        }

    def restore_channel_branding(self, channel_id, *, keywords_raw, description, default_language):
        self.restores.append(
            {
                "keywords_raw": keywords_raw,
                "description": description,
                "default_language": default_language,
            }
        )
        if self.mode == "restore_raises":
            raise RuntimeError("restore exploded")
        if self.mode == "restore_noop":
            return
        if self.mode == "diverge_forever":
            self.state["description"] = "outra coisa"
            return
        self.read_fails_after_write = False
        self.keywords_raw = keywords_raw
        self.state.update(
            keywords=parse_keywords(keywords_raw),
            description=description,
            default_language=default_language,
        )

    def update_channel_branding(self, channel_id, *, keywords, description, default_language):
        self.writes.append(
            {
                "keywords": list(keywords),
                "description": description,
                "default_language": default_language,
            }
        )
        if self.mode == "stale_reads":
            return  # the server applied it, but reads keep showing the old state
        if self.mode == "interrupt_after_apply":
            self.state.update(
                keywords=list(keywords), description=description, default_language=default_language
            )
            raise KeyboardInterrupt
        if self.mode == "raise_after_apply":
            self.state.update(
                keywords=list(keywords), description=description, default_language=default_language
            )
            raise RuntimeError("write exploded after apply")
        stuck = self.mode == "diverge" and len(self.writes) == 1
        if self.mode == "diverge_forever" or stuck:
            self.state["description"] = "outra coisa"  # the API altered the text
            self.state["keywords"] = list(keywords)
            self.state["default_language"] = default_language
            return
        self.state.update(
            keywords=list(keywords), description=description, default_language=default_language
        )


def _auth(h: str = "deadbeef") -> MasterAuthorization:
    return MasterAuthorization(owner_order_hash=h, granted_at=datetime.now(UTC))


def _intent(channel: str = CHANNEL, payload: dict | None = None, **kw) -> PublicationIntent:
    base = {
        "owner_order_hash": "deadbeef",
        "channel_id": channel,
        "source_id": channel,
        "candidate_id": channel,
        "operation": "update_channel_branding",
        "source_hashes": ("a" * 64,),
        "metadata_payload": payload or dict(NEW),
    }
    base.update(kw)
    return PublicationIntent(**base)


def _gateway(api) -> PublicationGateway:
    gateway = PublicationGateway(api=api, expected_channel_id=CHANNEL)
    gateway.metadata_verify_attempts = 1
    gateway.channel_verify_attempts = 1
    return gateway


def test_branding_keeps_untouched_fields_and_reads_back():
    api = FakeChannelApi()
    receipt = _gateway(api).apply(_intent(), authorization=_auth())
    assert receipt.readback_matches is True and receipt.processing_status == "succeeded"
    assert receipt.remote_video_id == CHANNEL and receipt.target_kind == "channel"
    assert api.state["trailer"] == "TRAILER12345"
    assert api.state["keywords"] == NEW["keywords"]
    assert api.state["description"] == NEW["description"]
    assert api.state["default_language"] == "pt-BR"
    assert len(api.writes) == 1


def test_branding_already_equal_succeeds_without_write():
    api = FakeChannelApi()
    api.state.update(NEW)
    receipt = _gateway(api).apply(_intent(), authorization=_auth())
    assert receipt.readback_matches is True
    assert api.writes == []


def test_branding_rolls_back_when_readback_diverges():
    api = FakeChannelApi(mode="diverge")
    receipt = _gateway(api).apply(_intent(), authorization=_auth())
    assert receipt.readback_matches is False and receipt.processing_status == "failed"
    assert len(api.writes) == 1 and len(api.restores) == 1
    assert api.restores[0] == {
        "keywords_raw": "",
        "description": "texto antigo",
        "default_language": "en",
    }
    assert api.state["description"] == "texto antigo"
    assert api.state["trailer"] == "TRAILER12345"


def test_branding_unconfirmed_rollback_raises():
    api = FakeChannelApi(mode="diverge_forever")
    with pytest.raises(PublicationGatewayError, match="rollback"):
        _gateway(api).apply(_intent(), authorization=_auth())


def test_branding_write_exception_after_apply_rolls_back_and_reraises():
    api = FakeChannelApi(mode="raise_after_apply")
    with pytest.raises(RuntimeError, match="write exploded"):
        _gateway(api).apply(_intent(), authorization=_auth())
    assert len(api.restores) == 1
    assert api.state["description"] == "texto antigo" and api.state["default_language"] == "en"


def test_branding_readback_exception_rolls_back_and_reraises():
    api = FakeChannelApi()
    api.read_fails_after_write = True
    with pytest.raises(RuntimeError, match="readback exploded"):
        _gateway(api).apply(_intent(), authorization=_auth())
    assert len(api.restores) == 1
    assert api.state["description"] == "texto antigo"


def test_branding_rollback_restores_raw_keywords_with_quotes_and_commas():
    api = FakeChannelApi(mode="diverge")
    api.keywords_raw = 'a,b "x y'  # not valid for format_keywords
    api.state["keywords"] = parse_keywords(api.keywords_raw)
    receipt = _gateway(api).apply(_intent(), authorization=_auth())
    assert receipt.readback_matches is False
    assert api.restores[0]["keywords_raw"] == 'a,b "x y'
    assert api.keywords_raw == 'a,b "x y'
    assert len(api.writes) == 1  # the rollback never went through the validated write


def test_branding_rollback_that_raises_is_the_explicit_error():
    api = FakeChannelApi(mode="restore_raises")
    api.read_fails_after_write = True
    with pytest.raises(PublicationGatewayError, match="rollback"):
        _gateway(api).apply(_intent(), authorization=_auth())
    api = FakeChannelApi(mode="restore_noop")
    api.read_fails_after_write = True
    with pytest.raises(PublicationGatewayError, match="rollback"):
        _gateway(api).apply(_intent(), authorization=_auth())


def test_branding_refuses_a_channel_that_is_not_the_authenticated_one():
    api = FakeChannelApi(channel_id="UCother_channel_00000000")
    from src.application.services.publication.channel_guard import ChannelMismatchError

    with pytest.raises(ChannelMismatchError):
        _gateway(api).apply(_intent(), authorization=_auth())
    assert api.writes == []


def test_branding_refuses_when_remote_reports_another_channel():
    api = FakeChannelApi()
    original = api.get_channel_branding
    api.get_channel_branding = lambda: {**original(), "channel_id": "UCsomeone_else_000000000"}
    with pytest.raises(PublicationGatewayError, match="canal"):
        _gateway(api).apply(_intent(), authorization=_auth())
    assert api.writes == []


def test_intent_requires_channel_target_and_the_three_fields():
    with pytest.raises(InvalidPublicationIntentError):
        _intent(candidate_id="AbCdEfGhI01")
    with pytest.raises(InvalidPublicationIntentError):
        _intent(payload={"keywords": ["a"], "description": "x"})
    with pytest.raises(InvalidPublicationIntentError):
        _intent(payload={**NEW, "country": "BR"})
    with pytest.raises(InvalidPublicationIntentError):
        _intent(payload={**NEW, "keywords": "not a list"})


def test_intent_refuses_a_short_channel_id():
    with pytest.raises(InvalidPublicationIntentError):
        _intent(channel="UC_short")


def test_video_receipt_still_requires_an_eleven_char_id():
    with pytest.raises(InvalidPublicationReceiptError):
        PublicationReceipt("k", CHANNEL, datetime.now(UTC))
    assert PublicationReceipt("k", "AbCdEfGhI01", datetime.now(UTC)).target_kind == "video"
    assert PublicationReceipt("k", CHANNEL, datetime.now(UTC), target_kind="channel")
    with pytest.raises(InvalidPublicationReceiptError):
        PublicationReceipt("k", "bad id!", datetime.now(UTC), target_kind="channel")
    with pytest.raises(InvalidPublicationReceiptError):
        PublicationReceipt("k", "UC_short", datetime.now(UTC), target_kind="channel")


def _register(ledger, tmp_path, operations):
    package = tmp_path / "pkg.json"
    package.write_text("{}")
    order = OwnerOrder(
        channel_id=CHANNEL,
        target=CHANNEL,
        operations=frozenset(operations),
        selection_policy="all_strong",
        schedule_slots=(),
        cost_policy="standard",
        algorithm_versions={},
        issued_at=datetime.now(UTC),
    )
    return ledger.register(
        "o1",
        order,
        package_path=str(package),
        payload_sha256=hashlib.sha256(package.read_bytes()).hexdigest(),
    )


def test_channel_branding_order_authorizes_only_the_new_operation(tmp_path):
    ledger = OrderLedger(root=tmp_path / "orders")
    auth = _register(ledger, tmp_path, {"channel_branding"})
    assert ledger.check(
        auth, channel_id=CHANNEL, operation="update_channel_branding", target=CHANNEL
    )
    with pytest.raises(OrderLedgerError):
        ledger.check(auth, channel_id=CHANNEL, operation="update_metadata", target=CHANNEL)


def test_new_operation_is_rejected_without_the_channel_branding_order(tmp_path):
    ledger = OrderLedger(root=tmp_path / "orders")
    auth = _register(ledger, tmp_path, {"metadata", "publish", "thumbnail"})
    with pytest.raises(OrderLedgerError):
        ledger.check(auth, channel_id=CHANNEL, operation="update_channel_branding", target=CHANNEL)
    api = FakeChannelApi()
    gateway = PublicationGateway(api=api, expected_channel_id=CHANNEL, order_ledger=ledger)
    record = ledger._load("o1")
    intent = _intent(owner_order_hash=record["owner_order_hash"], order_id="o1")
    with pytest.raises(OrderLedgerError):
        gateway.apply(intent, authorization=auth)
    assert api.writes == []


def test_a_second_package_for_the_same_channel_is_not_taken_for_the_first():
    # The intent identity of a channel write is only the channel: the receipt key
    # must also carry the reviewed payload, or a new package would be skipped.
    api = FakeChannelApi()
    gateway = _gateway(api)
    gateway.apply(_intent(), authorization=_auth())
    second = dict(NEW, description="BertoRCSBPlays | outro texto")
    receipt = gateway.apply(_intent(payload=second), authorization=_auth())
    assert len(api.writes) == 2
    assert api.state["description"] == "BertoRCSBPlays | outro texto"
    assert receipt.readback_matches is True


def test_interrupt_after_the_write_was_sent_still_rolls_back():
    api = FakeChannelApi(mode="interrupt_after_apply")
    with pytest.raises(KeyboardInterrupt):
        _gateway(api).apply(_intent(), authorization=_auth())
    assert len(api.restores) == 1
    assert api.state["description"] == "texto antigo"
    assert api.state["default_language"] == "en"


def test_a_payload_over_the_limits_is_refused_before_any_write():
    api = FakeChannelApi()
    for bad in (
        dict(NEW, description="x" * 1001),
        dict(NEW, keywords=['foo "bar"']),
        dict(NEW, keywords=["termo longo " + str(n) for n in range(60)]),
    ):
        with pytest.raises((PublicationGatewayError, InvalidPublicationIntentError)):
            _gateway(api).apply(_intent(payload=bad), authorization=_auth())
    assert api.writes == [] and api.restores == []


def test_a_write_that_is_not_visible_yet_is_pending_and_never_rolled_back():
    api = FakeChannelApi(mode="stale_reads")
    receipt = _gateway(api).apply(_intent(), authorization=_auth())
    assert receipt.processing_status == "pending" and receipt.readback_matches is False
    assert len(api.writes) == 1 and api.restores == []


def test_a_third_state_still_rolls_back():
    api = FakeChannelApi(mode="diverge")
    receipt = _gateway(api).apply(_intent(), authorization=_auth())
    assert api.restores and api.state["description"] == "texto antigo"
    assert receipt.readback_matches is False
