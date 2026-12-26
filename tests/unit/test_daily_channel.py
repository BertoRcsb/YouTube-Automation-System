"""`preparar o canal` / `aplicar o canal` (spec 007 T18): local package, ledger order,
gateway write with readback, and the client/profile pieces they rest on."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
import yaml
from click.testing import CliRunner

from src.application.services import daily_channel
from src.application.services.authority.order_ledger import OrderLedger, OrderLedgerError
from src.application.services.daily_channel import (
    ChannelBrandingError,
    DailyChannel,
    load_channel_profile,
    prepare_channel_package,
)
from src.application.services.daily_session_store import DailySessionError
from src.domain.value_objects.channel_keywords import (
    DESCRIPTION_LIMIT,
    KEYWORD_LIMIT,
    format_keywords,
    parse_keywords,
)
from src.interfaces.cli import daily_commands
from src.interfaces.cli.daily_commands import parse_order

CHANNEL = "UC6nfEaEIdeBvJzt_jTfE0Dw"
PROFILE = {
    "keywords": ["arma reforger ps5", "milsim", "j4ckass"],
    "description": "BertoRCSBPlays | texto novo\n\n#milsim",
    "default_language": "pt-BR",
}


class FakeChannelClient:
    """Async client fake holding a full brandingSettings, counting writes."""

    def __init__(self, *, channel_id: str = CHANNEL, branding: dict | None = None):
        self.channel_id = channel_id
        self.branding = branding or {
            "channel": {
                "title": "BertoRCSBPlays",
                "description": "texto antigo",
                "keywords": "",
                "defaultLanguage": "en",
                "unsubscribedTrailer": "TRAILER12345",
                "trackingAnalyticsAccountId": "UA-1",
            },
            "image": {"bannerExternalUrl": "https://example.invalid/banner"},
        }
        self.events: list[tuple] = []

    async def get_authenticated_channel(self):
        self.events.append(("auth",))
        return SimpleNamespace(youtube_channel_id=self.channel_id)

    async def get_channel_branding(self) -> dict:
        self.events.append(("read",))
        channel = self.branding["channel"]
        return {
            "channel_id": self.channel_id,
            "branding_settings": copy.deepcopy(self.branding),
            "keywords": parse_keywords(channel.get("keywords", "")),
            "description": channel.get("description", ""),
            "default_language": channel.get("defaultLanguage"),
        }

    async def update_channel_branding(self, channel_id: str, branding_settings: dict) -> dict:
        self.events.append(("update", channel_id, copy.deepcopy(branding_settings)))
        self.branding = copy.deepcopy(branding_settings)
        return {}

    @property
    def writes(self) -> list[tuple]:
        return [event for event in self.events if event[0] == "update"]


def _service(
    tmp_path: Path, client: FakeChannelClient, profile: dict | None = None
) -> DailyChannel:
    return DailyChannel(
        storage=tmp_path / "storage",
        channel_id=CHANNEL,
        client_factory=lambda: client,
        ledger=OrderLedger(root=tmp_path / "storage" / "authority" / "orders"),
        profile=profile or PROFILE,
    )


# ---- keywords format and the shipped profile -------------------------------------


def test_keywords_roundtrip_and_500_char_budget():
    terms = ["arma reforger ps5", "milsim", "fps tático"]
    text = format_keywords(terms)
    assert text == '"arma reforger ps5" milsim "fps tático"'
    assert parse_keywords(text) == terms
    assert parse_keywords("a, b c, d") == ["a", "b c", "d"]
    assert parse_keywords("") == [] and parse_keywords(None) == []
    with pytest.raises(ValueError):
        format_keywords(["x" * 300, "y" * 300])


def test_shipped_profile_fits_the_youtube_limits():
    profile = load_channel_profile()
    assert profile["default_language"] == "pt"
    assert profile["keywords"][0] == "arma reforger ps5" and len(profile["keywords"]) == 20
    assert len(format_keywords(profile["keywords"])) <= KEYWORD_LIMIT
    assert len(profile["description"]) <= DESCRIPTION_LIMIT
    assert profile["description"].startswith("BertoRCSBPlays | Arma Reforger no PS5")
    assert "\n" in profile["description"]


def test_profile_over_limit_or_malformed_is_refused(tmp_path):
    path = tmp_path / "p.yaml"
    path.write_text(yaml.safe_dump({**PROFILE, "description": "x" * 1001}), encoding="utf-8")
    with pytest.raises(ChannelBrandingError):
        load_channel_profile(path)
    path.write_text(yaml.safe_dump({**PROFILE, "keywords": "not a list"}), encoding="utf-8")
    with pytest.raises(ChannelBrandingError):
        load_channel_profile(path)


# ---- prepare ----------------------------------------------------------------------


def test_prepare_only_reads_and_emits_ready_for_review(tmp_path):
    client = FakeChannelClient()
    result = _service(tmp_path, client).prepare()
    assert client.writes == []
    assert {event[0] for event in client.events} <= {"auth", "read"}
    assert result["status"] == "READY_FOR_REVIEW"
    path = Path(result["package_path"])
    assert path.parent == tmp_path / "storage" / "channel_branding"
    package = json.loads(path.read_text(encoding="utf-8"))
    assert package["kind"] == "channel_branding" and package["channel_id"] == CHANNEL
    assert package["report"]["status"] == "READY_FOR_REVIEW"
    assert package["before"]["description"] == "texto antigo"
    assert package["before"]["default_language"] == "en"
    assert package["after"]["keywords"] == PROFILE["keywords"]
    assert package["after"]["default_language"] == "pt-BR"
    assert set(package["diff"]) == {"keywords", "description", "default_language"}
    assert package["before_sha256"] and package["checks"]["keywords_chars"] <= 500
    assert package["checks"]["description_chars"] == len(PROFILE["description"])
    assert result["package_sha256"] in path.name


def test_prepare_is_idempotent_same_sha(tmp_path):
    client = FakeChannelClient()
    first = _service(tmp_path, client).prepare()
    second = _service(tmp_path, client).prepare()
    assert first["package_sha256"] == second["package_sha256"]
    assert first["package_path"] == second["package_path"]
    assert (
        len(list((tmp_path / "storage" / "channel_branding").glob("channel_branding-*.json"))) == 1
    )


def test_channel_equal_to_profile_returns_no_changes_and_no_package(tmp_path):
    client = FakeChannelClient()
    client.branding["channel"].update(
        keywords=format_keywords(PROFILE["keywords"]),
        description=PROFILE["description"],
        defaultLanguage="pt-BR",
    )
    result = _service(tmp_path, client).prepare()
    assert result["status"] == "SEM_MUDANCAS"
    assert not (tmp_path / "storage" / "channel_branding").exists()
    assert client.writes == []


def test_prepare_blocks_package_when_over_limit(tmp_path):
    bad = {**PROFILE, "description": "x" * 1001}
    with pytest.raises(ChannelBrandingError):
        _service(tmp_path, FakeChannelClient(), bad).prepare()
    bad = {**PROFILE, "keywords": ["k" * 250, "z" * 250]}
    with pytest.raises(ChannelBrandingError):
        _service(tmp_path, FakeChannelClient(), bad).prepare()
    assert not (tmp_path / "storage" / "channel_branding").exists()


def test_prepare_refuses_another_authenticated_channel(tmp_path):
    with pytest.raises(ChannelBrandingError):
        _service(tmp_path, FakeChannelClient(channel_id="UC_other")).prepare()


def test_prepare_package_function_is_pure(tmp_path):
    current = asyncio_run(FakeChannelClient().get_channel_branding())
    out = prepare_channel_package(
        channel_id=CHANNEL, current=current, profile=PROFILE, directory=tmp_path / "d"
    )
    assert out["status"] == "READY_FOR_REVIEW" and Path(out["package_path"]).is_file()


def asyncio_run(coro):
    import asyncio

    return asyncio.run(coro)


# ---- apply ------------------------------------------------------------------------


def test_apply_without_prepared_package_fails_without_calling_the_api(tmp_path):
    client = FakeChannelClient()
    with pytest.raises(ChannelBrandingError, match="preparar o canal"):
        _service(tmp_path, client).apply()
    assert client.events == []


def test_apply_registers_order_snapshots_writes_and_finalizes(tmp_path):
    client = FakeChannelClient()
    service = _service(tmp_path, client)
    prepared = service.prepare()
    result = service.apply()
    assert result["status"] == "VERIFIED" and result["readback_matches"] is True
    assert len(client.writes) == 1
    sent = client.writes[0][2]
    # the whole part is resent: untouched sub-fields survive, the three are replaced
    assert sent["channel"]["unsubscribedTrailer"] == "TRAILER12345"
    assert sent["channel"]["trackingAnalyticsAccountId"] == "UA-1"
    assert sent["image"] == {"bannerExternalUrl": "https://example.invalid/banner"}
    assert sent["channel"]["description"] == PROFILE["description"]
    assert sent["channel"]["defaultLanguage"] == "pt-BR"
    assert parse_keywords(sent["channel"]["keywords"]) == PROFILE["keywords"]
    assert len(sent["channel"]["keywords"]) <= 500
    # order: exact operation, target channel, package hash
    record = json.loads(
        next((tmp_path / "storage" / "authority" / "orders").glob("*.json")).read_text()
    )
    assert record["operations"] == ["channel_branding"] and record["target"] == CHANNEL
    assert record["payload_sha256"] == prepared["package_sha256"]
    assert record["finalized_at"] is not None
    # snapshot of the complete brandingSettings before the write
    snapshots = list((tmp_path / "storage" / "channel_branding" / "snapshots").glob("*.json"))
    assert len(snapshots) == 1
    snap = json.loads(snapshots[0].read_text())
    assert snap["branding_settings"]["channel"]["description"] == "texto antigo"
    assert snap["branding_settings"]["channel"]["unsubscribedTrailer"] == "TRAILER12345"


def test_apply_refuses_when_channel_changed_since_prepare(tmp_path):
    client = FakeChannelClient()
    service = _service(tmp_path, client)
    service.prepare()
    client.branding["channel"]["unsubscribedTrailer"] = "OTHER_TRAIL1"
    with pytest.raises(ChannelBrandingError, match="mudou"):
        service.apply()
    assert client.writes == []
    assert not list((tmp_path / "storage" / "authority" / "orders").glob("*.json"))


def test_second_apply_writes_nothing(tmp_path):
    client = FakeChannelClient()
    service = _service(tmp_path, client)
    service.prepare()
    service.apply()
    again = service.apply()
    assert again["status"] == "VERIFIED" and again["idempotent"] is True
    assert len(client.writes) == 1


def test_cached_succeeded_receipt_with_diverging_channel_is_pending(tmp_path, monkeypatch):
    client = FakeChannelClient()
    original = copy.deepcopy(client.branding)
    service = _service(tmp_path, client)
    service.prepare()
    monkeypatch.setattr(
        OrderLedger, "finalize", lambda self, order_id: (_ for _ in ()).throw(OSError("x"))
    )
    with pytest.raises(OSError):
        service.apply()
    assert len(client.writes) == 1
    client.branding = original  # the channel drifted back; the receipt is still cached
    monkeypatch.undo()
    result = service.apply()
    assert result["status"] == "PENDING" and result["readback_matches"] is False
    record = json.loads(
        next((tmp_path / "storage" / "authority" / "orders").glob("*.json")).read_text()
    )
    assert record["finalized_at"] is None


def test_existing_snapshot_with_other_content_is_refused(tmp_path, monkeypatch):
    client = FakeChannelClient()
    service = _service(tmp_path, client)
    service.prepare()
    monkeypatch.setattr(
        OrderLedger, "finalize", lambda self, order_id: (_ for _ in ()).throw(OSError("x"))
    )
    with pytest.raises(OSError):
        service.apply()
    snap = next((tmp_path / "storage" / "channel_branding" / "snapshots").glob("*.json"))
    snap.write_text(
        json.dumps({"channel_id": CHANNEL, "description": "adulterado"}), encoding="utf-8"
    )
    monkeypatch.undo()
    client.branding["channel"]["description"] = "texto antigo"
    client.branding["channel"]["keywords"] = ""
    client.branding["channel"]["defaultLanguage"] = "en"
    writes_before = len(client.writes)
    with pytest.raises(ChannelBrandingError, match="preparar o canal"):
        service.apply()
    assert len(client.writes) == writes_before


def test_package_edited_after_prepare_is_refused(tmp_path):
    client = FakeChannelClient()
    service = _service(tmp_path, client)
    prepared = service.prepare()
    path = Path(prepared["package_path"])
    package = json.loads(path.read_text(encoding="utf-8"))
    package["after"]["description"] = "texto trocado"
    path.write_text(json.dumps(package), encoding="utf-8")
    with pytest.raises((ChannelBrandingError, OrderLedgerError)):
        service.apply()
    assert client.writes == []


# ---- real client against a mocked service -----------------------------------------


@pytest.fixture
def yt():
    from src.infrastructure.youtube.youtube_client import YouTubeClient

    service = MagicMock()
    with patch("src.infrastructure.youtube.youtube_client.build", return_value=service):
        return YouTubeClient(MagicMock()), service


@pytest.mark.asyncio
async def test_get_channel_branding_reads_full_part(yt):
    client, service = yt
    service.channels.return_value.list.return_value.execute.return_value = {
        "items": [
            {
                "id": CHANNEL,
                "snippet": {"title": "T", "description": "d"},
                "brandingSettings": {
                    "channel": {
                        "keywords": '"arma reforger" milsim',
                        "description": "desc",
                        "defaultLanguage": "en",
                    },
                    "image": {"bannerExternalUrl": "u"},
                },
            }
        ]
    }
    got = await client.get_channel_branding()
    kwargs = service.channels.return_value.list.call_args.kwargs
    assert kwargs["part"] == "brandingSettings,snippet" and kwargs["mine"] is True
    assert got["channel_id"] == CHANNEL and got["keywords"] == ["arma reforger", "milsim"]
    assert got["description"] == "desc" and got["default_language"] == "en"
    assert got["branding_settings"]["image"] == {"bannerExternalUrl": "u"}


@pytest.mark.asyncio
async def test_update_channel_branding_resends_full_part(yt):
    client, service = yt
    body = {"channel": {"keywords": "a", "unsubscribedTrailer": "X"}, "image": {"k": "v"}}
    service.channels.return_value.update.return_value.execute.return_value = {}
    await client.update_channel_branding(CHANNEL, body)
    kwargs = service.channels.return_value.update.call_args.kwargs
    assert kwargs["part"] == "brandingSettings"
    assert kwargs["body"] == {"id": CHANNEL, "brandingSettings": body}


def test_remote_write_api_swaps_only_the_three_subfields():
    from src.infrastructure.youtube.remote_write_api import YouTubeRemoteWriteApi

    client = FakeChannelClient()
    api = YouTubeRemoteWriteApi(client, CHANNEL, Path("/nonexistent-dir-ignored/att.json"))
    api.update_channel_branding(
        CHANNEL,
        keywords=["arma reforger ps5", "milsim"],
        description="novo",
        default_language="pt-BR",
    )
    sent = client.writes[0][2]
    assert sent["channel"]["keywords"] == '"arma reforger ps5" milsim'
    assert sent["channel"]["title"] == "BertoRCSBPlays"
    assert sent["channel"]["unsubscribedTrailer"] == "TRAILER12345"
    assert api.get_channel_branding()["keywords"] == ["arma reforger ps5", "milsim"]
    with pytest.raises(ValueError):
        api.update_channel_branding(
            "UC_other", keywords=["a"], description="d", default_language="pt-BR"
        )
    with pytest.raises(ValueError):
        api.update_channel_branding(
            CHANNEL, keywords=["k" * 300, "z" * 300], description="d", default_language="pt-BR"
        )
    with pytest.raises(ValueError):
        api.update_channel_branding(
            CHANNEL, keywords=["a"], description="d" * 1001, default_language="pt-BR"
        )


def test_remote_write_api_restore_keeps_raw_values_without_validation():
    from src.infrastructure.youtube.remote_write_api import YouTubeRemoteWriteApi

    client = FakeChannelClient()
    api = YouTubeRemoteWriteApi(client, CHANNEL, Path("/nonexistent-dir-ignored/att.json"))
    raw = 'a,b "x ' + "k" * 600
    api.restore_channel_branding(
        CHANNEL, keywords_raw=raw, description="d" * 1500, default_language=""
    )
    sent = client.writes[0][2]["channel"]
    assert sent["keywords"] == raw and len(sent["description"]) == 1500
    assert "defaultLanguage" not in sent and sent["unsubscribedTrailer"] == "TRAILER12345"


# ---- CLI --------------------------------------------------------------------------


def test_channel_orders_parse():
    assert parse_order("preparar o canal")[0] == "channel_prepare"
    assert parse_order("Preparar o canal.")[0] == "channel_prepare"
    assert parse_order("aplicar o canal")[0] == "channel_apply"
    with pytest.raises(DailySessionError):
        parse_order("aplicar o canal agora")


def test_cli_prepare_reads_only_then_apply_without_package_fails(tmp_path, monkeypatch):
    client = FakeChannelClient()

    async def fake_read_client():
        return client

    monkeypatch.setattr(daily_commands, "_read_client", fake_read_client)
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path / "storage"))
    monkeypatch.setenv("YOUTUBE_EXPECTED_CHANNEL_ID", CHANNEL)
    monkeypatch.setattr(daily_channel, "load_channel_profile", lambda path=None: PROFILE)

    runner = CliRunner()
    bad = runner.invoke(daily_commands.daily, ["aplicar o canal"])
    assert bad.exit_code != 0 and "preparar o canal" in bad.output
    assert client.events == []

    ok = runner.invoke(daily_commands.daily, ["preparar o canal"])
    assert ok.exit_code == 0, ok.output
    assert "READY_FOR_REVIEW" in ok.output and "1000" in ok.output and "500" in ok.output
    assert client.writes == []
