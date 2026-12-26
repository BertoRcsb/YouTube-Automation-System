import json
from pathlib import Path

import pytest

from src.application.services.authority.order_ledger import OrderLedger
from src.application.services.daily_optimize import (
    OptimizeError,
    format_for,
    prepare_optimization,
    synthetic_state,
    validate_metadata,
)
from src.application.services.daily_publication import DailyPublication
from src.application.services.daily_session_store import DailySessionStore
from tests.unit.test_daily_publication_service import (
    CHANNEL,
    LIVE_ID,
    FakeYouTubeClient,
    RecordingGateway,
)

ANALYSIS = {
    "ai_analysis": {"key_moments": [{"description": "Travessia de ponte sob fogo"}]},
    "transcript_segments": [{"text": "Vamos pela ponte agora"}],
    "semantic_events": [],
}
RESEARCH = {"keywords": [{"keyword": "ponte"}]}


@pytest.fixture(autouse=True)
def _clear():
    RecordingGateway.instances.clear()


def _prep(tmp_path, client, **kw):
    media = tmp_path / "video.mp4"
    media.write_bytes(b"fake media")
    args = {
        "channel_id": CHANNEL,
        "client": client,
        "workdir": tmp_path / "work",
        "game": "Arma Reforger",
        "source": media,
        "fetch_source": None,
        "analyze": lambda *_: ANALYSIS,
        "research": lambda _c: RESEARCH,
    }
    args.update(kw)
    return prepare_optimization(LIVE_ID, **args)


def test_format_by_duration():
    assert format_for({"duration_seconds": 60}) == "shorts"
    assert format_for({"duration_seconds": 600}) == "cuts"
    assert format_for({"duration_seconds": 3600}) == "gameplay"


def test_validate_rejects_generic_and_oversized():
    with pytest.raises(OptimizeError, match="genérico"):
        validate_metadata("Short: atividade registrada (00:10)", "d", ["a"])
    with pytest.raises(OptimizeError, match="100"):
        validate_metadata("x" * 101, "d", ["a"])
    with pytest.raises(OptimizeError, match="5.000"):
        validate_metadata("t", "é" * 3000, ["a"])


def test_wrong_channel_and_missing_media_and_missing_evidence_block(tmp_path):
    with pytest.raises(OptimizeError, match="não pertence"):
        prepare_optimization(
            LIVE_ID,
            channel_id="UC_other",
            client=FakeYouTubeClient(),
            workdir=tmp_path / "w",
            game=None,
            source=None,
            fetch_source=None,
            analyze=lambda *_: ANALYSIS,
            research=lambda _c: RESEARCH,
        )
    with pytest.raises(OptimizeError, match="Sem mídia"):
        _prep(tmp_path, FakeYouTubeClient(), source=None)
    with pytest.raises(OptimizeError, match="evidência"):
        _prep(
            tmp_path, FakeYouTubeClient(), analyze=lambda *_: {"ai_analysis": {"key_moments": []}}
        )


def test_prepare_apply_is_idempotent_and_keeps_visibility(tmp_path, monkeypatch):
    client = FakeYouTubeClient()
    result = _prep(tmp_path, client)
    package = result["package"]
    assert package["report"]["status"] == "READY_FOR_REVIEW"
    assert package["report"]["before"]["title"] == "Existing live"
    assert package["report"]["privacy_before"] == "public"

    monkeypatch.setattr(
        "src.application.services.daily_publication.PublicationGateway", RecordingGateway
    )
    store = DailySessionStore(tmp_path / "live_sessions", CHANNEL)
    service = DailyPublication(
        store=store, ledger=OrderLedger(tmp_path / "orders"), client_factory=lambda: client
    )
    state = synthetic_state(package)
    order_id = service.register_optimization(state=state, package_path=result["package_path"])
    first = service.apply_optimization(order_id=order_id, state=state, video_id=LIVE_ID)
    again = service.apply_optimization(order_id=order_id, state=state, video_id=LIVE_ID)

    assert first["status"] == "VERIFIED" and first["privacy_status"] == "public"
    assert again["idempotent"] is True
    assert client.videos[LIVE_ID]["title"] == package["title"]
    assert [e for e in client.events if e[0] == "update_video_metadata"] and len(
        [e for e in client.events if e[0] == "update_video_metadata"]
    ) == 1
    assert not any(e[0] in {"update_video_privacy", "schedule_video"} for e in client.events)
    assert json.loads(Path(result["package_path"]).read_text())["existing_video_id"] == LIVE_ID


def test_order_for_another_video_is_rejected(tmp_path, monkeypatch):
    client = FakeYouTubeClient()
    result = _prep(tmp_path, client)
    monkeypatch.setattr(
        "src.application.services.daily_publication.PublicationGateway", RecordingGateway
    )
    service = DailyPublication(
        store=DailySessionStore(tmp_path / "live_sessions", CHANNEL),
        ledger=OrderLedger(tmp_path / "orders"),
        client_factory=lambda: client,
    )
    state = synthetic_state(result["package"])
    order_id = service.register_optimization(state=state, package_path=result["package_path"])
    with pytest.raises(ValueError, match="does not match"):
        service.apply_optimization(order_id=order_id, state=state, video_id="OtherVideo1")


def test_cli_order_prepares_and_applies_end_to_end(tmp_path, monkeypatch):
    import json as _json

    from click.testing import CliRunner

    from src.application.services import daily_media
    from src.interfaces.cli import daily_commands

    client = FakeYouTubeClient()
    media = tmp_path / "video.mp4"
    media.write_bytes(b"fake media")

    async def read_client():
        return client

    monkeypatch.setenv("STORAGE_PATH", str(tmp_path / "storage"))
    monkeypatch.setenv("YOUTUBE_EXPECTED_CHANNEL_ID", CHANNEL)
    monkeypatch.setattr(daily_commands, "_read_client", read_client)
    monkeypatch.setattr(daily_media, "_analysis", lambda *_: ANALYSIS)
    monkeypatch.setattr(
        "src.application.services.daily_publication.PublicationGateway", RecordingGateway
    )
    monkeypatch.setattr(
        daily_commands,
        "_publication",
        lambda cls, store: cls(
            store=store, ledger=OrderLedger(tmp_path / "orders"), client_factory=lambda: client
        ),
    )
    out = CliRunner().invoke(
        daily_commands.daily,
        [
            f"otimizar o vídeo https://youtu.be/{LIVE_ID}",
            "--game",
            "Arma Reforger",
            "--source",
            str(media),
        ],
    )
    assert out.exit_code == 0, out.output
    payload = _json.loads(out.output[out.output.index("{") :])
    assert payload["status"] == "VERIFIED" and payload["video_id"] == LIVE_ID
    assert (
        payload["before"]["title"] == "Existing live"
        and payload["after"]["title"] != "Existing live"
    )


def _optimize_with_cover(tmp_path, monkeypatch, *, refuse):
    import hashlib

    client = FakeYouTubeClient()
    result = _prep(tmp_path, client)
    cover = tmp_path / "cover.jpg"
    cover.write_bytes(b"new cover")
    package = {
        **result["package"],
        "thumbnail_path": str(cover),
        "thumbnail_sha256": hashlib.sha256(cover.read_bytes()).hexdigest(),
    }
    path = tmp_path / "work" / "package-with-cover.json"
    path.write_text(json.dumps(package))
    monkeypatch.setattr(
        "src.application.services.daily_publication.PublicationGateway", RecordingGateway
    )
    if refuse:
        original = RecordingGateway.apply

        def refusing(self, intent, *, authorization):
            if intent.operation == "set_thumbnail":
                raise RuntimeError("HTTP 403 forbidden")
            return original(self, intent, authorization=authorization)

        monkeypatch.setattr(RecordingGateway, "apply", refusing)
    service = DailyPublication(
        store=DailySessionStore(tmp_path / "live_sessions", CHANNEL),
        ledger=OrderLedger(tmp_path / "orders"),
        client_factory=lambda: client,
    )
    state = synthetic_state(package)
    order_id = service.register_optimization(state=state, package_path=str(path))
    return client, service.apply_optimization(order_id=order_id, state=state, video_id=LIVE_ID)


def test_optimization_replaces_the_cover_with_readback(tmp_path, monkeypatch):
    """Spec 002 RF-13 / D-05 (CA-11): metadata and new cover, visibility untouched."""
    client, out = _optimize_with_cover(tmp_path, monkeypatch, refuse=False)
    assert out["status"] == "VERIFIED" and out["thumbnail"]["applied"] is True
    assert any(e[0] == "set_thumbnail" for e in client.events)
    assert not any(e[0] in {"update_video_privacy", "schedule_video"} for e in client.events)


def test_cover_refusal_keeps_verified_metadata_and_reports(tmp_path, monkeypatch):
    client, out = _optimize_with_cover(tmp_path, monkeypatch, refuse=True)
    assert out["status"] == "VERIFIED"
    assert out["thumbnail"]["applied"] is False and "403" in out["thumbnail"]["error"]


def _cli_setup(tmp_path, monkeypatch, client):
    """CLI with fake client, no art provider, no research and no gateway calls."""
    from src.application.services import daily_media, daily_research
    from src.interfaces.cli import daily_commands

    media = tmp_path / "video.mp4"
    media.write_bytes(b"fake media")

    async def read_client():
        return client

    async def no_research(*_args, **_kwargs):
        return {}

    monkeypatch.setenv("STORAGE_PATH", str(tmp_path / "storage"))
    monkeypatch.setenv("YOUTUBE_EXPECTED_CHANNEL_ID", CHANNEL)
    monkeypatch.setenv("DAILY_ART_AI", "0")
    monkeypatch.setattr(daily_commands, "_read_client", read_client)
    monkeypatch.setattr(daily_media, "_analysis", lambda *_: ANALYSIS)
    monkeypatch.setattr(daily_research, "collect_daily_research", no_research)
    monkeypatch.setattr(
        "src.application.services.daily_publication.PublicationGateway", RecordingGateway
    )
    return daily_commands, media


def _use_ledger(tmp_path, monkeypatch, client, daily_commands):
    monkeypatch.setattr(
        daily_commands,
        "_publication",
        lambda cls, store: cls(
            store=store, ledger=OrderLedger(tmp_path / "orders"), client_factory=lambda: client
        ),
    )


def test_parse_optimize_orders_with_and_without_accents():
    from src.interfaces.cli import daily_commands

    link = f"https://youtu.be/{LIVE_ID}"
    for phrase in (
        f"preparar otimização do vídeo {link}",
        f"preparar otimizacao do video {LIVE_ID}",
    ):
        assert daily_commands.parse_order(phrase) == ("optimize_prepare", (), {"video_id": LIVE_ID})
    for phrase in (f"aplicar otimização do vídeo {link}", f"aplicar otimizacao do video {LIVE_ID}"):
        assert daily_commands.parse_order(phrase) == ("optimize_apply", (), {"video_id": LIVE_ID})
    assert daily_commands.parse_order(f"otimizar o vídeo {link}") == (
        "optimize",
        (),
        {"video_id": LIVE_ID},
    )


def test_prepare_writes_latest_without_order_or_write(tmp_path, monkeypatch):
    import hashlib

    from click.testing import CliRunner

    client = FakeYouTubeClient()
    daily_commands, media = _cli_setup(tmp_path, monkeypatch, client)

    def forbidden(*_args, **_kwargs):
        raise AssertionError("preparar não pode registrar ordem nem usar o ledger")

    monkeypatch.setattr(daily_commands, "_publication", forbidden)
    out = CliRunner().invoke(
        daily_commands.daily,
        [
            f"preparar otimização do vídeo https://youtu.be/{LIVE_ID}",
            "--game",
            "Arma Reforger",
            "--source",
            str(media),
        ],
    )
    assert out.exit_code == 0, out.output
    payload = json.loads(out.output[out.output.index("{") :])
    assert payload["status"] == "READY_FOR_REVIEW" and payload["video_id"] == LIVE_ID
    assert set(payload) == {"status", "video_id", "package", "before", "after", "art"}
    assert (
        payload["before"]["title"] == "Existing live"
        and payload["after"]["title"] != "Existing live"
    )

    latest_path = tmp_path / "storage" / "optimizations" / LIVE_ID / "latest.json"
    latest = json.loads(latest_path.read_text(encoding="utf-8"))
    assert latest["package"] == payload["package"]
    assert (
        latest["package_sha256"]
        == hashlib.sha256(Path(payload["package"]).read_bytes()).hexdigest()
    )
    assert RecordingGateway.instances == []
    assert not any(
        e[0] in {"update_video_metadata", "set_thumbnail", "update_video_privacy", "schedule_video"}
        for e in client.events
    )
    assert client.videos[LIVE_ID]["title"] == "Existing live"


def test_apply_after_prepare_is_verified(tmp_path, monkeypatch):
    from click.testing import CliRunner

    client = FakeYouTubeClient()
    daily_commands, media = _cli_setup(tmp_path, monkeypatch, client)
    runner = CliRunner()
    prep = runner.invoke(
        daily_commands.daily,
        [
            f"preparar otimização do vídeo {LIVE_ID}",
            "--game",
            "Arma Reforger",
            "--source",
            str(media),
        ],
    )
    assert prep.exit_code == 0, prep.output
    prepared = json.loads(prep.output[prep.output.index("{") :])

    _use_ledger(tmp_path, monkeypatch, client, daily_commands)
    out = runner.invoke(daily_commands.daily, [f"aplicar otimização do vídeo {LIVE_ID}"])
    assert out.exit_code == 0, out.output
    payload = json.loads(out.output[out.output.index("{") :])
    assert payload["status"] == "VERIFIED" and payload["video_id"] == LIVE_ID
    assert payload["before"]["title"] == "Existing live"
    assert (
        client.videos[LIVE_ID]["title"] == prepared["after"]["title"] == payload["after"]["title"]
    )
    assert [e for e in client.events if e[0] == "update_video_metadata"]


def test_apply_without_prepare_fails(tmp_path, monkeypatch):
    from click.testing import CliRunner

    client = FakeYouTubeClient()
    daily_commands, _media = _cli_setup(tmp_path, monkeypatch, client)
    _use_ledger(tmp_path, monkeypatch, client, daily_commands)
    out = CliRunner().invoke(daily_commands.daily, [f"aplicar otimizacao do video {LIVE_ID}"])
    assert out.exit_code != 0
    assert "prepare a otimização antes" in out.output
    assert not any(e[0] == "update_video_metadata" for e in client.events)


def test_apply_refuses_package_changed_after_review(tmp_path, monkeypatch):
    from click.testing import CliRunner

    client = FakeYouTubeClient()
    daily_commands, media = _cli_setup(tmp_path, monkeypatch, client)
    runner = CliRunner()
    prep = runner.invoke(
        daily_commands.daily,
        [
            f"preparar otimização do vídeo {LIVE_ID}",
            "--game",
            "Arma Reforger",
            "--source",
            str(media),
        ],
    )
    assert prep.exit_code == 0, prep.output
    package = json.loads(prep.output[prep.output.index("{") :])["package"]
    Path(package).write_text('{"title": "trocado"}', encoding="utf-8")

    _use_ledger(tmp_path, monkeypatch, client, daily_commands)
    out = runner.invoke(daily_commands.daily, [f"aplicar otimização do vídeo {LIVE_ID}"])
    assert out.exit_code != 0
    assert "O pacote mudou depois da revisão; prepare de novo" in out.output
    assert not any(e[0] == "update_video_metadata" for e in client.events)


def test_optimize_art_takes_the_game_universe_and_the_gpnvg_only_for_arma(tmp_path, monkeypatch):
    """Spec 018 (T4): the detected game picks the universe; the GPNVG-18 sheet is Arma-only."""
    from src.application.services import daily_art
    from src.interfaces.cli import daily_commands

    nvg = tmp_path / "reference_assets" / "nvg_gpnvg18"
    nvg.mkdir(parents=True)
    (nvg / "sheet.png").write_bytes(b"sheet")
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    monkeypatch.delenv("DAILY_ART_AI", raising=False)
    calls: list[dict] = []

    class _Registry:
        def __init__(self, *_args, **_kwargs):
            pass

        async def image_providers(self):
            return []

    async def _fake_generate(**kwargs):
        calls.append(kwargs)
        return {"status": "FALLBACK_PROMPT", "reasons": ["teste"]}

    monkeypatch.setattr("src.infrastructure.ai.registry.ProviderRegistry", _Registry)
    monkeypatch.setattr("src.infrastructure.secrets.get_secret_provider", lambda: None)
    monkeypatch.setattr(daily_art, "generate_daily_art", _fake_generate)

    def prepared(title):
        return {"package": {"title": title, "existing_video_id": title[:6]}}

    gt7 = daily_commands._optimize_art(
        prepared("Gran Turismo 7: chuva na Nordschleife"), "Gran Turismo 7", tmp_path
    )
    assert gt7["status"] == "FALLBACK_PROMPT"
    gt7_body = calls[-1]["prompt"].split("NÃO inclua:")[0]
    assert "GRAN TURISMO 7" in calls[-1]["prompt"] and "GPNVG" not in gt7_body
    assert "carro na pista molhada de chuva" in gt7_body
    assert calls[-1]["references"] == []

    daily_commands._optimize_art(
        prepared("Arma Reforger: operação ao vivo"), "Arma Reforger", tmp_path
    )
    assert "GPNVG-18" in calls[-1]["prompt"] and "ARMA REFORGER" in calls[-1]["prompt"]
    assert calls[-1]["references"] == [b"sheet"]


def test_optimize_art_segue_o_estilo_do_perfil_so_para_arma(tmp_path, monkeypatch):
    """Spec 018 (T16): thumbnail.estilo do perfil vale na capa do vídeo; GT7 usa o próprio universo."""
    import yaml

    from src.application.services import channel_profile, daily_art
    from src.interfaces.cli import daily_commands

    root = Path(__file__).resolve().parents[2]
    data = yaml.safe_load(
        (root / "config/channels/berto-rcsb-plays.yaml").read_text(encoding="utf-8")
    )
    data["thumbnail"]["estilo"] = "estudo_018"
    profile = tmp_path / "perfil-estudo.yaml"
    profile.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    monkeypatch.setenv("CHANNEL_PROFILE", str(profile))
    channel_profile._load_cached.cache_clear()
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))
    monkeypatch.delenv("DAILY_ART_AI", raising=False)
    calls: list[dict] = []

    class _Registry:
        def __init__(self, *_args, **_kwargs):
            pass

        async def image_providers(self):
            return []

    async def _fake_generate(**kwargs):
        calls.append(kwargs)
        return {"status": "FALLBACK_PROMPT", "reasons": ["teste"]}

    monkeypatch.setattr("src.infrastructure.ai.registry.ProviderRegistry", _Registry)
    monkeypatch.setattr("src.infrastructure.secrets.get_secret_provider", lambda: None)
    monkeypatch.setattr(daily_art, "generate_daily_art", _fake_generate)

    def prepared(title):
        return {"package": {"title": title, "existing_video_id": title[:6]}}

    arma = daily_commands._optimize_art(
        prepared("Arma Reforger: Operação noturna na luneta, você atiraria?"),
        "Arma Reforger",
        tmp_path,
    )
    assert arma["style_version"] == "estudo_018"
    assert "cena de DIA" in calls[-1]["prompt"] and "BERTO RCSB" not in calls[-1]["prompt"]

    gt7 = daily_commands._optimize_art(
        prepared("Gran Turismo 7: chuva na Nordschleife"), "Gran Turismo 7", tmp_path
    )
    assert "style_version" not in gt7
    assert "cena de DIA" not in calls[-1]["prompt"] and "GRAN TURISMO 7" in calls[-1]["prompt"]


def test_best_moment_descricao_do_detector_nao_vira_resumo() -> None:
    from src.application.services.daily_optimize import _best_moment

    analysis = {
        "ai_analysis": {
            "key_moments": [
                {
                    "description": "High visual activity frame from local asset "
                    "(contrast=79.2, sharpness=5792.8)"
                }
            ]
        },
        "transcript_segments": [{"text": "Vamos pela ponte agora"}],
    }
    momento = _best_moment(analysis)
    assert momento["factual_summary"] == ""
    assert momento["transcript_evidence"] == [{"text": "Vamos pela ponte agora"}]


def test_best_moment_mantem_descricao_factual() -> None:
    from src.application.services.daily_optimize import _best_moment

    analysis = {
        "ai_analysis": {"key_moments": [{"description": "Travessia de ponte sob fogo"}]},
        "transcript_segments": [],
    }
    assert _best_moment(analysis)["factual_summary"] == "Travessia de ponte sob fogo"


def test_validate_metadata_recusa_texto_do_detector() -> None:
    with pytest.raises(OptimizeError):
        validate_metadata(
            "High visual activity frame from local asset", "Descrição normal.", ["ponte"]
        )
    with pytest.raises(OptimizeError):
        validate_metadata(
            "Travessia de ponte sob fogo",
            "Frame (contrast=79.2, sharpness=5792.8)",
            ["ponte"],
        )
    validate_metadata("Travessia de ponte sob fogo", "Descrição normal.", ["ponte"])


# --- T30: `--so-titulo` (troca só o título) e limite de tempo na análise -----------

TITLE_NEW = "A travessia da ponte que quase acabou mal"
LONG_DESCRIPTION = (
    "Nesta sessão seguimos a equipe pela estrada do norte até a ponte, " * 6
).strip()
TAGS_ATUAIS = ["arma reforger", "ps5"]


def _title_client(description=LONG_DESCRIPTION):
    client = FakeYouTubeClient()
    client.videos[LIVE_ID].update({"description": description, "tags": list(TAGS_ATUAIS)})
    return client


def _title_only(tmp_path, client, title=TITLE_NEW):
    from src.application.services.daily_optimize import prepare_title_only

    return prepare_title_only(
        LIVE_ID, channel_id=CHANNEL, client=client, workdir=tmp_path / "work", title=title
    )


def test_title_only_troca_so_o_titulo(tmp_path):
    client = _title_client()
    result = _title_only(tmp_path, client)
    package = result["package"]
    assert package["title"] == TITLE_NEW
    assert package["description"] == LONG_DESCRIPTION
    assert package["tags"] == TAGS_ATUAIS
    assert package["category_id"] == "20"
    assert package["report"]["before"]["title"] == "Existing live"
    assert package["report"]["before"]["description"] == LONG_DESCRIPTION
    assert "thumbnail_path" not in package and package["report"]["chapters"] is None
    assert Path(result["package_path"]).is_file()
    # Só leitura até aqui: nada foi escrito no vídeo.
    assert client.videos[LIVE_ID]["title"] == "Existing live"
    assert not any(e[0] == "update_video_metadata" for e in client.events)


def test_title_only_recusa_descricao_curta(tmp_path):
    client = _title_client(description="Descrição curta")
    with pytest.raises(
        OptimizeError, match="descrição atual curta demais para servir de evidência"
    ):
        _title_only(tmp_path, client)


@pytest.mark.parametrize(
    "title, motivo",
    [
        ("Partida de 20 minutos na ponte", "minutos"),
        ("high visual activity na ponte", "detector"),
        ("Existing live", "igual ao atual"),
    ],
)
def test_title_only_recusa_titulo_ruim(tmp_path, title, motivo):
    with pytest.raises(OptimizeError, match=motivo):
        _title_only(tmp_path, _title_client(), title=title)


def test_title_only_pacote_passa_pelo_registro_e_so_muda_o_titulo(tmp_path, monkeypatch):
    client = _title_client()
    result = _title_only(tmp_path, client)
    before = dict(client.videos[LIVE_ID])
    monkeypatch.setattr(
        "src.application.services.daily_publication.PublicationGateway", RecordingGateway
    )
    service = DailyPublication(
        store=DailySessionStore(tmp_path / "live_sessions", CHANNEL),
        ledger=OrderLedger(tmp_path / "orders"),
        client_factory=lambda: client,
    )
    state = synthetic_state(result["package"])
    order_id = service.register_optimization(state=state, package_path=result["package_path"])
    applied = service.apply_optimization(order_id=order_id, state=state, video_id=LIVE_ID)

    assert applied["status"] == "VERIFIED"
    after = client.videos[LIVE_ID]
    assert {k for k in after if after[k] != before.get(k)} == {"title"}
    assert after["title"] == TITLE_NEW
    assert [e for e in client.events if e[0] == "update_video_metadata"] == [
        ("update_video_metadata", LIVE_ID)
    ]
    assert not any(
        e[0] in {"set_thumbnail", "update_video_privacy", "schedule_video"} for e in client.events
    )


def test_cli_so_titulo_prepara_e_aplica_sem_analisar(tmp_path, monkeypatch):
    import hashlib

    from click.testing import CliRunner

    from src.application.services import daily_media, daily_vod

    client = _title_client()
    daily_commands, _media = _cli_setup(tmp_path, monkeypatch, client)

    def proibido(*_args, **_kwargs):
        raise AssertionError("--so-titulo não baixa nem analisa o vídeo")

    monkeypatch.setattr(daily_media, "_analysis", proibido)
    monkeypatch.setattr(daily_vod, "fetch_own_vod", proibido)
    runner = CliRunner()
    prep = runner.invoke(
        daily_commands.daily,
        [f"preparar otimização do vídeo {LIVE_ID}", "--so-titulo", "--title", TITLE_NEW],
    )
    assert prep.exit_code == 0, prep.output
    payload = json.loads(prep.output[prep.output.index("{") :])
    assert payload["status"] == "READY_FOR_REVIEW" and payload["video_id"] == LIVE_ID
    assert payload["before"]["title"] == "Existing live" and payload["after"]["title"] == TITLE_NEW
    assert payload["after"]["description"] == payload["before"]["description"] == LONG_DESCRIPTION
    assert payload["art"]["status"] == "SKIPPED"
    latest = json.loads(
        (tmp_path / "storage" / "optimizations" / LIVE_ID / "latest.json").read_text()
    )
    assert (
        latest["package_sha256"]
        == hashlib.sha256(Path(payload["package"]).read_bytes()).hexdigest()
    )
    assert client.videos[LIVE_ID]["title"] == "Existing live"

    _use_ledger(tmp_path, monkeypatch, client, daily_commands)
    out = runner.invoke(daily_commands.daily, [f"aplicar otimização do vídeo {LIVE_ID}"])
    assert out.exit_code == 0, out.output
    applied = json.loads(out.output[out.output.index("{") :])
    assert applied["status"] == "VERIFIED"
    assert client.videos[LIVE_ID]["title"] == TITLE_NEW
    assert client.videos[LIVE_ID]["description"] == LONG_DESCRIPTION
    assert client.videos[LIVE_ID]["tags"] == TAGS_ATUAIS


def test_cli_so_titulo_exige_title_e_so_vale_na_preparacao(tmp_path, monkeypatch):
    from click.testing import CliRunner

    client = _title_client()
    daily_commands, _media = _cli_setup(tmp_path, monkeypatch, client)
    runner = CliRunner()
    sem_title = runner.invoke(
        daily_commands.daily, [f"preparar otimização do vídeo {LIVE_ID}", "--so-titulo"]
    )
    assert sem_title.exit_code != 0
    assert 'Use --so-titulo com --title "<título novo>"' in sem_title.output
    outra_ordem = runner.invoke(daily_commands.daily, ["status", "--so-titulo"])
    assert outra_ordem.exit_code != 0
    assert "Use --so-titulo somente com `preparar otimização do vídeo`" in outra_ordem.output
    assert not any(e[0] == "update_video_metadata" for e in client.events)


def test_analise_com_limite_de_tempo_devolve_o_controle(tmp_path, monkeypatch):
    import threading

    from click.testing import CliRunner

    from src.application.services import daily_media

    client = FakeYouTubeClient()
    daily_commands, media = _cli_setup(tmp_path, monkeypatch, client)
    release = threading.Event()

    def analise_presa(*_args):
        release.wait(10)
        return ANALYSIS

    monkeypatch.setattr(daily_media, "_analysis", analise_presa)
    monkeypatch.setenv("OPTIMIZE_ANALYSIS_TIMEOUT_S", "0.2")
    try:
        out = CliRunner().invoke(
            daily_commands.daily,
            [
                f"preparar otimização do vídeo {LIVE_ID}",
                "--game",
                "Arma Reforger",
                "--source",
                str(media),
            ],
        )
    finally:
        release.set()
    assert out.exit_code != 0
    assert "A análise do vídeo passou de" in out.output
    assert "use `--so-titulo --title ...` para trocar só o título" in out.output
    assert "OPTIMIZE_ANALYSIS_TIMEOUT_S" in out.output
    assert not any(e[0] == "update_video_metadata" for e in client.events)


def test_limite_de_tempo_invalido_e_erro_claro(tmp_path, monkeypatch):
    from click.testing import CliRunner

    client = FakeYouTubeClient()
    daily_commands, media = _cli_setup(tmp_path, monkeypatch, client)
    monkeypatch.setenv("OPTIMIZE_ANALYSIS_TIMEOUT_S", "abc")
    out = CliRunner().invoke(
        daily_commands.daily,
        [
            f"preparar otimização do vídeo {LIVE_ID}",
            "--game",
            "Arma Reforger",
            "--source",
            str(media),
        ],
    )
    assert out.exit_code != 0
    assert "OPTIMIZE_ANALYSIS_TIMEOUT_S deve ser um número de segundos maior que zero" in out.output


# --- `--texto-proprio` (título, descrição e tags escritos e revisados por uma pessoa) -------

TEXTO_PROPRIO = {
    "title": "A travessia da ponte que quase acabou mal | Arma Reforger PS5",
    "description": "Cruzamos a ponte do norte sob fogo e quase tudo deu errado.\n\n#armareforger #ps5",
    "tags": ["Arma Reforger", "arma reforger ps5", "travessia da ponte"],
}


def _own_text(tmp_path, client, text=None):
    from src.application.services.daily_optimize import prepare_own_text

    return prepare_own_text(
        LIVE_ID,
        channel_id=CHANNEL,
        client=client,
        workdir=tmp_path / "work",
        text=TEXTO_PROPRIO if text is None else text,
    )


def test_texto_proprio_monta_o_pacote_sem_escrever_no_video(tmp_path):
    client = _title_client()
    result = _own_text(tmp_path, client)
    package = result["package"]
    assert package["title"] == TEXTO_PROPRIO["title"]
    from src.application.services.channel_links import ensure_links_block

    assert package["description"] == ensure_links_block(TEXTO_PROPRIO["description"])
    assert package["tags"] == TEXTO_PROPRIO["tags"]
    assert package["report"]["scope"] == "texto_proprio"
    assert package["report"]["before"]["title"] == "Existing live"
    assert "thumbnail_path" not in package
    assert Path(result["package_path"]).is_file()
    assert not any(e[0] == "update_video_metadata" for e in client.events)


@pytest.mark.parametrize(
    "mudanca, motivo",
    [
        ({"tags": []}, "precisa de tags"),
        ({"tags": ["a", "A"]}, "repetidas"),
        ({"tags": [f"tag-longa-{n:02d}-" + "x" * 30 for n in range(15)]}, "500 caracteres"),
        ({"description": ""}, "title e description"),
        ({"title": "Partida de 20 minutos na ponte"}, "minutos"),
    ],
)
def test_texto_proprio_recusa_texto_ruim(tmp_path, mudanca, motivo):
    with pytest.raises(OptimizeError, match=motivo):
        _own_text(tmp_path, _title_client(), text={**TEXTO_PROPRIO, **mudanca})


def test_texto_proprio_passa_pelo_registro_e_muda_so_titulo_descricao_e_tags(tmp_path, monkeypatch):
    client = _title_client()
    result = _own_text(tmp_path, client)
    before = dict(client.videos[LIVE_ID])
    monkeypatch.setattr(
        "src.application.services.daily_publication.PublicationGateway", RecordingGateway
    )
    service = DailyPublication(
        store=DailySessionStore(tmp_path / "live_sessions", CHANNEL),
        ledger=OrderLedger(tmp_path / "orders"),
        client_factory=lambda: client,
    )
    state = synthetic_state(result["package"])
    order_id = service.register_optimization(state=state, package_path=result["package_path"])
    applied = service.apply_optimization(order_id=order_id, state=state, video_id=LIVE_ID)

    assert applied["status"] == "VERIFIED"
    after = client.videos[LIVE_ID]
    assert {k for k in after if after[k] != before.get(k)} == {"title", "description", "tags"}
    assert not any(
        e[0] in {"set_thumbnail", "update_video_privacy", "schedule_video"} for e in client.events
    )
