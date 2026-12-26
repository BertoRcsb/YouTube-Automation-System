"""Fluxo de capas (spec 017, T2.1b/T2.2). Tudo em tmp_path, sem rede, sem codex, sem imagem real."""

from __future__ import annotations

import hashlib
import io
import json
import os
import random
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from src.application.ports.providers import GeneratedImage
from src.application.ports.youtube_gateway import YouTubeVideoData
from src.application.services import daily_art, daily_thumbnail_ledger
from src.application.services import daily_cover_flow as flow_module
from src.application.services.daily_cover_audit import STYLE_VERSION, CoverAudit
from src.application.services.daily_cover_flow import (
    OUTRO_JOGO_MOTIVO,
    _prepare_one,
    apply_date_rule,
    belongs_to_game,
    inbox_images,
    list_videos_for_audit,
    load_cover_packages,
    mark_package_applied,
    prepare_covers,
    receive_covers,
    run_audit,
    title_headline,
    write_inbox,
)


def _png(seed: int, size: tuple[int, int] = (64, 36)) -> bytes:
    """PNG de ruído com semente: determinístico e com dhash distinto por semente."""
    rnd = random.Random(seed)
    img = Image.new("RGB", size)
    img.putdata(
        [
            (rnd.randrange(256), rnd.randrange(256), rnd.randrange(256))
            for _ in range(size[0] * size[1])
        ]
    )
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture(autouse=True)
def _no_logo_files(monkeypatch):
    """O atestado de logos lê um YAML pelo cwd; nos testes ele não deve depender disso."""
    monkeypatch.setattr(daily_art, "logo_assets", lambda layout=None: None)


class FakeYouTubeClient:
    """Cliente de leitura falso: só list_channel_videos e enrich_video_metadata."""

    def __init__(self, videos: list[YouTubeVideoData], *, enrich_skip: set[str] | None = None):
        self._videos = videos
        self._enrich_skip = enrich_skip or set()
        self.batches: list[int] = []

    async def list_channel_videos(self, uploads_playlist_id: str):
        return list(self._videos), 1

    async def enrich_video_metadata(self, video_ids: list[str]):
        self.batches.append(len(video_ids))
        by_id = {video.youtube_video_id: video for video in self._videos}
        return {
            video_id: by_id[video_id]
            for video_id in video_ids
            if video_id in by_id and video_id not in self._enrich_skip
        }


class FakeProvider:
    name = "fake"

    def __init__(self, *, fail: bool = False, size: tuple[int, int] = (1600, 900)):
        self.fail = fail
        self.size = size
        self.calls = 0

    async def is_available(self) -> bool:
        return True

    async def generate(
        self,
        prompt,
        *,
        negative_prompt=None,
        aspect_ratio="16:9",
        reference_images=None,
        seed=None,
        n=1,
    ):
        self.calls += 1
        if self.fail:
            raise RuntimeError("cota esgotada")
        return [
            GeneratedImage(
                image_bytes=_png(self.calls, self.size),
                mime="image/png",
                provider=self.name,
                model="fake-1",
                prompt=prompt,
                negative_prompt=None,
                width=self.size[0],
                height=self.size[1],
                cost_usd_estimate=0.0,
            )
        ]


def _video(
    video_id: str,
    *,
    title: str = "Arma Reforger ao vivo",
    published: str = "2026-11-01T22:30:00Z",
    privacy: str = "public",
    duration: float | None = 7200.0,
    views: int | None = 40,
    thumbnails: dict | None = None,
) -> YouTubeVideoData:
    return YouTubeVideoData(
        youtube_video_id=video_id,
        title=title,
        published_at=published,
        duration_seconds=duration,
        privacy_status=privacy,
        view_count=views,
        thumbnails=thumbnails
        if thumbnails is not None
        else {"default": {"url": f"https://i/{video_id}.jpg"}},
    )


def _row(
    video_id: str,
    *,
    fmt: str = "live",
    style: str = "manual_out30",
    views: int | None = 10,
    published: str = "2026-11-01T22:30:00Z",
    source: str = "date_rule",
) -> dict:
    return {
        "format": fmt,
        "published_at": published,
        "views_28d": views,
        "applied": None,
        "cover_dhash": None,
        "cover_sha256": None,
        "style": style,
        "style_source": source,
        "style_confidence": 0.5,
    }


def _video_meta(
    video_id: str,
    *,
    fmt: str = "live",
    title: str = "Arma Reforger ao vivo",
    published: str = "2026-11-01T22:30:00Z",
) -> dict:
    return {"id": video_id, "title": title, "published_at": published, "format": fmt}


# --- list_videos_for_audit ----------------------------------------------------


async def test_list_videos_filters_private_and_picks_biggest_thumbnail():
    client = FakeYouTubeClient(
        [
            _video(
                "pub", thumbnails={"standard": {"url": "https://s"}, "high": {"url": "https://h"}}
            ),
            _video("unl", privacy="unlisted", title="Gameplay", duration=900.0),
            _video("priv", privacy="private"),
            _video("sched", privacy="private", thumbnails={"default": {"url": "https://d"}}),
        ]
    )

    rows = await list_videos_for_audit(client, "PL-uploads")

    assert [row["id"] for row in rows] == ["pub", "unl"]
    assert rows[0]["cover_url"] == "https://s"  # sem maxres, standard vem antes de high
    assert rows[0]["format"] == "live"
    assert rows[1]["format"] == "video"
    assert rows[0]["views_28d"] == rows[0]["views_total"] == 40


async def test_list_videos_cover_order_maxres_first_and_none_views():
    client = FakeYouTubeClient(
        [
            _video(
                "a",
                thumbnails={"maxres": {"url": "https://m"}, "default": {"url": "https://d"}},
                views=None,
            )
        ]
    )

    rows = await list_videos_for_audit(client, "PL")

    assert rows[0]["cover_url"] == "https://m"
    assert rows[0]["views_28d"] is None
    assert rows[0]["views_total"] is None


async def test_list_videos_short_and_skipped_enrichment():
    client = FakeYouTubeClient(
        [
            _video("short", title="Corte #shorts", duration=45.0, published="2026-12-01T00:00:00Z"),
            _video("ghost"),
        ],
        enrich_skip={"ghost"},
    )

    rows = await list_videos_for_audit(client, "PL")

    assert [row["id"] for row in rows] == ["short"]
    assert rows[0]["format"] == "short"


async def test_list_videos_batches_of_50_and_limit():
    videos = [_video(f"v{i}", title="Gameplay", duration=600.0) for i in range(120)]
    client = FakeYouTubeClient(videos)

    rows = await list_videos_for_audit(client, "PL")
    assert client.batches == [50, 50, 20]
    assert len(rows) == 120

    client_limited = FakeYouTubeClient(videos)
    limited = await list_videos_for_audit(client_limited, "PL", limit=7)
    assert len(limited) == 7
    assert client_limited.batches == [7]


# --- apply_date_rule -----------------------------------------------------------


def test_date_rule_new_live_old_live_short_and_attestation():
    videos = [
        _video_meta("live_new", published="2026-12-08T22:30:00Z"),
        _video_meta("live_old", published="2026-12-06T22:30:00Z"),
        _video_meta("video_new", fmt="video", title="Gameplay", published="2026-12-09T10:00:00Z"),
        _video_meta("short_new", fmt="short", title="Corte", published="2026-12-09T10:00:00Z"),
        _video_meta("attested", published="2026-12-10T22:30:00Z"),
        _video_meta("judged", published="2026-12-10T22:30:00Z"),
    ]
    doc = {
        "videos": {
            "live_new": _row(
                "live_new", style="desconhecido", source="hash", published="2026-12-08T22:30:00Z"
            ),
            "live_old": _row(
                "live_old", style="desconhecido", source="hash", published="2026-12-06T22:30:00Z"
            ),
            "video_new": _row("video_new", fmt="video", style="desconhecido", source="hash"),
            "short_new": _row("short_new", fmt="short", style="desconhecido", source="hash"),
            "attested": _row("attested", style=STYLE_VERSION, source="attestation"),
            "judged": _row("judged", style="desconhecido", source="judge"),
        }
    }

    out = apply_date_rule(doc, videos)
    styles = {vid: (row["style"], row["style_source"]) for vid, row in out["videos"].items()}

    assert styles["live_new"] == ("spec014", "date_rule")
    assert styles["live_old"] == ("manual_out30", "date_rule")
    assert out["videos"]["live_new"]["style_confidence"] == 0.5
    assert styles["video_new"] == ("desconhecido", "hash")
    assert styles["short_new"] == ("desconhecido", "hash")
    assert styles["attested"] == (STYLE_VERSION, "attestation")
    assert styles["judged"] == ("desconhecido", "judge")
    # não muta o documento de entrada
    assert doc["videos"]["live_new"]["style"] == "desconhecido"


def test_date_rule_cutoff_is_inclusive_for_new_lives():
    videos = [
        _video_meta("on_cutoff", published="2026-12-07T00:00:00Z"),
        _video_meta("day_before", published="2026-12-06T23:59:59Z"),
    ]
    doc = {
        "videos": {
            "on_cutoff": _row("on_cutoff", style="desconhecido", source="hash"),
            "day_before": _row("day_before", style="desconhecido", source="hash"),
        }
    }

    out = apply_date_rule(doc, videos)

    assert out["videos"]["on_cutoff"]["style"] == "spec014"
    assert out["videos"]["day_before"]["style"] == "manual_out30"


# --- run_audit -------------------------------------------------------------------


def test_run_audit_summary_and_file(tmp_path: Path):
    videos = [
        {
            **_video_meta("live_new", published="2026-12-08T22:30:00Z"),
            "views_28d": 5,
            "cover_url": "https://x",
        },
        {
            **_video_meta("live_old", published="2026-11-01T22:30:00Z"),
            "views_28d": 9,
            "cover_url": "https://y",
        },
        {
            **_video_meta(
                "video_new", fmt="video", title="Gameplay", published="2026-12-09T10:00:00Z"
            ),
            "views_28d": 3,
            "cover_url": "https://z",
        },
        {
            **_video_meta(
                "short_new", fmt="short", title="Corte", published="2026-12-09T10:00:00Z"
            ),
            "views_28d": 1,
            "cover_url": "https://w",
        },
    ]
    images = {v["id"]: _png(i) for i, v in enumerate(videos)}
    audit = CoverAudit(
        path=tmp_path / "channel_inventory" / "covers.json",
        approved_dir=tmp_path / "approved_vazio",
    )

    summary = run_audit(
        tmp_path, videos, fetch_cover=lambda video: images[video["id"]], audit=audit
    )

    assert summary["status"] == "AUDITADO"
    assert summary["total"] == 4
    assert summary["por_estilo"] == {"spec014": 1, "manual_out30": 1, "desconhecido": 2}
    # live_old (manual_out30) e video_new (desconhecido) estão fora do padrão
    assert summary["desatualizadas"] == 2
    assert summary["shorts_fora"] == 1
    saved = json.loads(Path(summary["path"]).read_text(encoding="utf-8"))
    assert set(saved["videos"]) == {"live_new", "live_old", "video_new", "short_new"}
    assert saved["videos"]["live_new"]["style"] == "spec014"
    assert saved["videos"]["live_new"]["style_source"] == "date_rule"
    assert saved["videos"]["short_new"]["style"] == "desconhecido"


def test_run_audit_default_path_and_failed_download(tmp_path: Path):
    videos = [
        {**_video_meta("only", published="2026-12-08T22:30:00Z"), "views_28d": 1, "cover_url": None}
    ]
    summary = run_audit(
        tmp_path,
        videos,
        fetch_cover=lambda video: None,
        audit=CoverAudit(
            path=tmp_path / "channel_inventory" / "covers.json", approved_dir=tmp_path / "vazio"
        ),
    )

    assert Path(summary["path"]) == tmp_path / "channel_inventory" / "covers.json"
    # capa que não baixou nunca é classificada por heurística de data
    assert summary["por_estilo"] == {"desconhecido": 1}


# --- prepare_covers --------------------------------------------------------------


def _audit_doc(*rows: tuple[str, dict]) -> dict:
    return {"videos": dict(rows)}


async def test_prepare_covers_writes_valid_package(tmp_path: Path):
    previous = _png(900, (80, 45))
    provider = FakeProvider()
    doc = _audit_doc(("v1", _row("v1", views=50)))
    videos = {"v1": _video_meta("v1", title="Arma Reforger: Operação no Texas ao vivo")}

    result = await prepare_covers(
        tmp_path,
        audit_doc=doc,
        videos_by_id=videos,
        providers=[provider],
        fetch_cover=lambda video: previous,
        channel_id="UC123",
        out_dir=tmp_path / "cover_packages",
    )

    assert result["status"] == "PREPARADO"
    assert result["quantidade_pedida"] == 5
    assert result["falhas"] == []
    assert len(result["pacotes"]) == 1
    pacote = result["pacotes"][0]
    assert pacote["video_id"] == "v1"
    assert pacote["provider"] == "fake"

    package_path = Path(pacote["package_path"])
    assert package_path.parent == tmp_path / "cover_packages" / "v1"
    raw = package_path.read_bytes()
    body = json.loads(raw.decode("utf-8"))
    assert package_path.name == f"package-{hashlib.sha256(raw).hexdigest()[:16]}.json"

    assert body["kind"] == "cover"
    assert body["existing_video_id"] == "v1"
    assert body["channel_id"] == "UC123"
    assert body["session_id"] == body["run_id"] == "cover-v1"
    assert body["style_version"] == STYLE_VERSION
    assert body["provider"] == "fake"
    assert body["report"]["status"] == "READY_FOR_REVIEW"
    assert body["report"]["before_style"] == "manual_out30"
    assert body["report"]["video_title"] == "Arma Reforger: Operação no Texas ao vivo"
    assert body["prompt"]

    final = Path(body["thumbnail_path"]).read_bytes()
    assert hashlib.sha256(final).hexdigest() == body["thumbnail_sha256"]
    with Image.open(io.BytesIO(final)) as image:
        assert image.size == (1280, 720)

    old = Path(body["previous_cover_path"])
    assert old.read_bytes() == previous
    assert body["previous_cover_sha256"] == hashlib.sha256(previous).hexdigest()

    entries = daily_thumbnail_ledger.load_entries(tmp_path)
    cover_rows = [row for row in entries if row.get("key") == "generated:cover:v1"]
    assert len(cover_rows) == 1
    assert cover_rows[0]["image_sha256"] == body["thumbnail_sha256"]
    assert cover_rows[0]["kind"] == "live"


async def test_prepare_covers_video_kind_uses_video_prompt(tmp_path: Path):
    provider = FakeProvider()
    doc = _audit_doc(("g1", _row("g1", fmt="video", style="desconhecido", source="hash")))
    videos = {
        "g1": _video_meta(
            "g1",
            fmt="video",
            title="Arma Reforger: Gameplay do Texas",
            published="2026-12-09T10:00:00Z",
        )
    }

    result = await prepare_covers(
        tmp_path,
        audit_doc=doc,
        videos_by_id=videos,
        providers=[provider],
        fetch_cover=lambda video: _png(7),
        channel_id="UC",
        out_dir=tmp_path / "pk",
    )

    assert result["status"] == "PREPARADO"
    body = json.loads(Path(result["pacotes"][0]["package_path"]).read_text(encoding="utf-8"))
    assert body["report"]["before_style"] == "desconhecido"
    assert body["previous_cover_path"].endswith("previous-cover.jpg")


async def test_prepare_covers_skips_video_without_previous_cover(tmp_path: Path):
    provider = FakeProvider()
    doc = _audit_doc(("v1", _row("v1", views=50)), ("v2", _row("v2", views=20)))
    videos = {"v1": _video_meta("v1"), "v2": _video_meta("v2")}

    result = await prepare_covers(
        tmp_path,
        audit_doc=doc,
        videos_by_id=videos,
        providers=[provider],
        fetch_cover=lambda video: None if video["id"] == "v1" else _png(3),
        channel_id="UC",
        out_dir=tmp_path / "pk",
    )

    assert [p["video_id"] for p in result["pacotes"]] == ["v2"]
    assert result["falhas"] == [{"video_id": "v1", "motivo": "capa antiga não baixada"}]
    assert not list((tmp_path / "pk").glob("v1/package-*"))


async def test_prepare_covers_provider_exception_becomes_failure(tmp_path: Path):
    provider = FakeProvider(fail=True)
    doc = _audit_doc(("v1", _row("v1")))

    result = await prepare_covers(
        tmp_path,
        audit_doc=doc,
        videos_by_id={"v1": _video_meta("v1")},
        providers=[provider],
        fetch_cover=lambda video: _png(1),
        channel_id="UC",
        out_dir=tmp_path / "pk",
    )

    assert result["status"] == "FALHOU"
    assert result["pacotes"] == []
    assert len(result["falhas"]) == 1
    assert result["falhas"][0]["video_id"] == "v1"
    assert "RuntimeError" in result["falhas"][0]["motivo"]
    assert provider.calls == 1


async def test_prepare_covers_quantity_is_respected(tmp_path: Path):
    provider = FakeProvider()
    doc = _audit_doc(
        ("a", _row("a", views=30)),
        ("b", _row("b", views=20)),
        ("c", _row("c", views=10)),
    )
    videos = {vid: _video_meta(vid) for vid in ("a", "b", "c")}

    result = await prepare_covers(
        tmp_path,
        audit_doc=doc,
        videos_by_id=videos,
        providers=[provider],
        fetch_cover=lambda video: _png(5),
        channel_id="UC",
        quantity=2,
        out_dir=tmp_path / "pk",
    )

    assert [p["video_id"] for p in result["pacotes"]] == ["a", "b"]
    assert result["quantidade_pedida"] == 2
    assert provider.calls == 2


async def test_prepare_covers_never_prepares_short(tmp_path: Path):
    provider = FakeProvider()
    doc = _audit_doc(("s1", _row("s1", fmt="short", style="desconhecido", source="hash")))
    videos = {"s1": _video_meta("s1", fmt="short", title="Corte")}

    result = await prepare_covers(
        tmp_path,
        audit_doc=doc,
        videos_by_id=videos,
        providers=[provider],
        fetch_cover=lambda video: _png(2),
        channel_id="UC",
        out_dir=tmp_path / "pk",
    )

    assert result["status"] == "NADA_A_FAZER"
    assert result["pacotes"] == []
    assert provider.calls == 0


async def test_prepare_covers_nothing_outdated(tmp_path: Path):
    doc = _audit_doc(("ok", _row("ok", style=STYLE_VERSION, source="attestation")))

    result = await prepare_covers(
        tmp_path,
        audit_doc=doc,
        videos_by_id={"ok": _video_meta("ok")},
        providers=[FakeProvider()],
        fetch_cover=lambda video: _png(4),
        channel_id="UC",
        out_dir=tmp_path / "pk",
    )

    assert result == {"status": "NADA_A_FAZER", "pacotes": [], "falhas": [], "quantidade_pedida": 5}


# --- load_cover_packages / mark_package_applied -----------------------------


async def test_load_and_mark_applied(tmp_path: Path):
    out_dir = tmp_path / "pk"
    doc = _audit_doc(("v1", _row("v1", views=50)))

    result = await prepare_covers(
        tmp_path,
        audit_doc=doc,
        videos_by_id={"v1": _video_meta("v1")},
        providers=[FakeProvider()],
        fetch_cover=lambda video: _png(6),
        channel_id="UC",
        out_dir=out_dir,
    )
    package_path = Path(result["pacotes"][0]["package_path"])

    assert load_cover_packages(out_dir) == [package_path]

    applied = mark_package_applied(package_path, {"status": "APLICADO", "video_id": "v1"})
    assert applied == package_path.parent / "applied.json"
    record = json.loads(applied.read_text(encoding="utf-8"))
    assert record["package"] == package_path.name
    assert record["result"] == {"status": "APLICADO", "video_id": "v1"}

    assert load_cover_packages(out_dir) == []


async def test_load_returns_newer_package_after_applied(tmp_path: Path):
    out_dir = tmp_path / "pk"
    doc = _audit_doc(("v1", _row("v1", views=50)))
    result = await prepare_covers(
        tmp_path,
        audit_doc=doc,
        videos_by_id={"v1": _video_meta("v1")},
        providers=[FakeProvider()],
        fetch_cover=lambda video: _png(6),
        channel_id="UC",
        out_dir=out_dir,
    )
    old_package = Path(result["pacotes"][0]["package_path"])
    mark_package_applied(old_package, {"status": "APLICADO"})

    newer = old_package.parent / "package-0000000000000000.json"
    newer.write_text(json.dumps({"kind": "cover"}), encoding="utf-8")
    later = old_package.stat().st_mtime + 10
    os.utime(newer, (later, later))

    assert load_cover_packages(out_dir) == [newer]


def test_load_cover_packages_missing_dir(tmp_path: Path):
    assert load_cover_packages(tmp_path / "nao_existe") == []


def test_date_rule_marks_old_non_live_covers_but_not_recent_ones():
    unknown = {"style": "desconhecido", "style_source": "hash", "style_confidence": 0.0}
    doc = {
        "videos": {
            "old_video": dict(unknown),
            "old_short": dict(unknown),
            "new_video": dict(unknown),
            "new_short": dict(unknown),
        }
    }
    videos = [
        _video_meta("old_video", fmt="video", published="2026-10-01T10:00:00Z"),
        _video_meta("old_short", fmt="short", published="2026-11-20T10:00:00Z"),
        _video_meta("new_video", fmt="video", published="2026-12-08T10:00:00Z"),
        _video_meta("new_short", fmt="short", published="2026-12-09T10:00:00Z"),
    ]

    result = apply_date_rule(doc, videos)["videos"]

    assert result["old_video"]["style"] == "manual_out30"
    assert result["old_short"]["style"] == "manual_out30"
    assert result["new_video"]["style"] == "desconhecido"
    assert result["new_short"]["style"] == "desconhecido"
    assert result["old_video"]["style_source"] == "date_rule"


# --- caixa de entrada (faixa Gemini por arquivo) ----------------------------------


class CodexQuotaError(Exception):
    """Mesmo nome da exceção real: o fluxo reconhece a cota pelo nome."""


class QuotaProvider(FakeProvider):
    name = "codex"

    async def generate(self, prompt, **kwargs):
        self.calls += 1
        raise CodexQuotaError("limite de uso")


def _fake_refine(*, refined: bool, reason: str = "ok"):
    async def refine(image_bytes: bytes):
        return SimpleNamespace(
            image_bytes=_png(55, (1600, 900)),
            refined=refined,
            reason=reason,
            metrics={"score": 0.9},
        )

    return refine


def _inbox_video(storage: Path, video_id: str, image: bytes, name: str = "gemini.png") -> Path:
    folder = storage / "cover_inbox" / video_id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(image)
    return folder


def test_write_inbox_cria_prompt_e_referencia(tmp_path: Path):
    folder = write_inbox(
        tmp_path,
        video={"id": "v1", "title": "Operação ao vivo"},
        prompt="PROMPT FINAL",
        reference=_png(1),
    )

    text = (folder / "prompt.md").read_text(encoding="utf-8")
    assert "Operação ao vivo" in text and "PROMPT FINAL" in text
    assert "anexe referencia.png" in text and "gemini.png" in text
    assert (folder / "referencia.png").read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"


def test_write_inbox_sem_referencia_nao_apaga_a_imagem_do_dono(tmp_path: Path):
    folder = _inbox_video(tmp_path, "v2", _png(2))

    write_inbox(tmp_path, video={"id": "v2", "title": "x"}, prompt="p", reference=None)

    assert (folder / "gemini.png").is_file()
    assert (folder / "prompt.md").is_file()
    assert not (folder / "referencia.png").exists()


def test_inbox_images_pega_a_mais_nova_e_ignora_processadas(tmp_path: Path):
    pasta_a = _inbox_video(tmp_path, "a", _png(1), name="gemini.png")
    (pasta_a / "gemini.jpg").write_bytes(_png(2))
    os.utime(pasta_a / "gemini.png", (1000, 1000))
    os.utime(pasta_a / "gemini.jpg", (2000, 2000))
    _inbox_video(tmp_path, "b", _png(3), name="gemini.webp")
    pasta_c = _inbox_video(tmp_path, "c", _png(4), name="gemini.png")
    (pasta_c / "processed.json").write_text("{}", encoding="utf-8")
    (tmp_path / "cover_inbox" / "d").mkdir()
    (tmp_path / "cover_inbox" / "d" / "prompt.md").write_text("x", encoding="utf-8")

    found = inbox_images(tmp_path)

    assert set(found) == {"a", "b"}
    assert found["a"].name == "gemini.jpg"
    assert found["b"].name == "gemini.webp"
    assert inbox_images(tmp_path / "nao_existe") == {}


async def test_prepare_one_usa_imagem_da_caixa_sem_chamar_provedor(tmp_path: Path):
    provider = FakeProvider()
    _inbox_video(tmp_path, "v1", _png(10, (1600, 900)))

    package, motivo = await _prepare_one(
        video=_video_meta("v1", title="Arma Reforger: Operação ao vivo"),
        before_style="manual_out30",
        previous=_png(900, (80, 45)),
        storage=tmp_path,
        root=tmp_path / "pk",
        providers=[provider],
        channel_id="UC",
        game="Arma Reforger",
        platform="PS5",
        avoid=[],
        recent_hashes=[],
        refine=_fake_refine(refined=True),
    )

    assert motivo is None
    assert provider.calls == 0
    assert package["provider"] == "gemini+codex" and package["refined"] is True
    body = json.loads(Path(package["package_path"]).read_text(encoding="utf-8"))
    assert body["source"] == "gemini_app"
    assert body["provider"] == "gemini+codex"
    assert body["refine_metrics"] == {"score": 0.9}
    assert body["report"]["video_title"] == "Arma Reforger: Operação ao vivo"
    final = Path(body["thumbnail_path"])
    assert final.name == "cover-new.jpg" and final.stat().st_size < 2_000_000
    with Image.open(final) as image:
        assert image.size == (1280, 720)
    processed = json.loads((tmp_path / "cover_inbox" / "v1" / "processed.json").read_text())
    assert processed["package"] == Path(package["package_path"]).name
    assert inbox_images(tmp_path) == {}


async def test_prepare_one_refino_descartado_mantem_o_gemini(tmp_path: Path):
    provider = FakeProvider()
    _inbox_video(tmp_path, "v1", _png(11, (1600, 900)))

    package, motivo = await _prepare_one(
        video=_video_meta("v1"),
        before_style=None,
        previous=_png(900, (80, 45)),
        storage=tmp_path,
        root=tmp_path / "pk",
        providers=[provider],
        channel_id="UC",
        game="Arma Reforger",
        platform="PS5",
        avoid=[],
        recent_hashes=[],
        refine=_fake_refine(refined=False, reason="perdeu o estilo"),
    )

    assert motivo is None and provider.calls == 0
    assert package["provider"] == "gemini" and package["refined"] is False
    body = json.loads(Path(package["package_path"]).read_text(encoding="utf-8"))
    assert body["provider"] == "gemini"
    assert body["refine_reason"] == "perdeu o estilo"


async def test_receive_covers_caixa_vazia_nada_na_caixa(tmp_path: Path):
    out = await receive_covers(tmp_path, audit_doc=_audit_doc(), videos_by_id={}, channel_id="UC")

    assert out == {"status": "NADA_NA_CAIXA", "pacotes": [], "falhas": []}


async def test_receive_covers_monta_pacote_sem_gerar_nada(tmp_path: Path):
    out_dir = tmp_path / "pk"
    doc = _audit_doc(("v1", _row("v1", views=50)))
    videos = {"v1": _video_meta("v1")}
    provider = FakeProvider()
    # `preparar capas` antes: deixa a capa antiga e o contexto da caixa (aqui, sem imagem na caixa)
    await prepare_covers(
        tmp_path,
        audit_doc=doc,
        videos_by_id=videos,
        providers=[provider],
        fetch_cover=lambda video: _png(13, (80, 45)),
        channel_id="UC",
        out_dir=out_dir,
    )
    assert provider.calls == 1
    _inbox_video(tmp_path, "v1", _png(14, (1600, 900)))

    out = await receive_covers(
        tmp_path,
        audit_doc=doc,
        videos_by_id=videos,
        channel_id="UC",
        refine=_fake_refine(refined=True),
        out_dir=out_dir,
    )

    assert out["status"] == "RECEBIDO" and out["falhas"] == []
    assert [p["provider"] for p in out["pacotes"]] == ["gemini+codex"]
    body = json.loads(Path(out["pacotes"][0]["package_path"]).read_text(encoding="utf-8"))
    assert body["previous_cover_sha256"] == hashlib.sha256(_png(13, (80, 45))).hexdigest()
    assert body["prompt"]
    assert provider.calls == 1  # o recebimento não chamou provedor
    assert inbox_images(tmp_path) == {}


async def test_prepare_covers_cota_de_geracao_para_o_lote(tmp_path: Path):
    provider = QuotaProvider()
    doc = _audit_doc(("a", _row("a", views=30)), ("b", _row("b", views=20)))

    result = await prepare_covers(
        tmp_path,
        audit_doc=doc,
        videos_by_id={"a": _video_meta("a"), "b": _video_meta("b")},
        providers=[provider],
        fetch_cover=lambda video: _png(5),
        channel_id="UC",
        out_dir=tmp_path / "pk",
    )

    assert result["status"] == "COTA_ESGOTADA"
    assert result["pacotes"] == []
    assert "CodexQuotaError" in result["cota"]
    assert len(result["falhas"]) == 1
    assert provider.calls == 1  # o segundo vídeo nem foi tentado


async def test_prepare_covers_cota_do_refino_para_o_lote_e_fica_parcial(tmp_path: Path):
    _inbox_video(tmp_path, "a", _png(20, (1600, 900)))
    _inbox_video(tmp_path, "b", _png(21, (1600, 900)))
    doc = _audit_doc(("a", _row("a", views=30)), ("b", _row("b", views=20)))
    provider = FakeProvider()

    result = await prepare_covers(
        tmp_path,
        audit_doc=doc,
        videos_by_id={"a": _video_meta("a"), "b": _video_meta("b")},
        providers=[provider],
        fetch_cover=lambda video: _png(5, (80, 45)),
        channel_id="UC",
        out_dir=tmp_path / "pk",
        refine=_fake_refine(refined=False, reason="codex: CodexQuotaError: cota"),
    )

    assert result["status"] == "PARCIAL"
    assert [p["video_id"] for p in result["pacotes"]] == ["a"]
    assert result["cota"].startswith("codex: CodexQuotaError")
    assert provider.calls == 0
    assert "b" in inbox_images(tmp_path)  # o segundo não foi processado


def test_processed_gemini_folder_is_skipped_not_regenerated(tmp_path):
    import asyncio

    from src.application.services import daily_cover_flow as flow

    inbox = tmp_path / "cover_inbox" / "VIDPROC0001"
    inbox.mkdir(parents=True)
    (inbox / "processed.json").write_text("{}", encoding="utf-8")

    class _NeverCalled:
        name = "fake"

        async def is_available(self):
            raise AssertionError("must not generate for an already processed Gemini image")

    result = asyncio.run(
        flow.prepare_covers(
            tmp_path,
            audit_doc={
                "videos": {
                    "VIDPROC0001": {"format": "live", "style": "manual_out30", "views_28d": 9}
                }
            },
            videos_by_id={
                "VIDPROC0001": {
                    "id": "VIDPROC0001",
                    "title": "Arma Reforger ao vivo",
                    "format": "live",
                }
            },
            providers=[_NeverCalled()],
            fetch_cover=lambda video: _png(7),
            channel_id="UC123",
            out_dir=tmp_path / "cover_packages",
        )
    )

    assert result["pacotes"] == []
    assert any("já processada" in row["motivo"] for row in result["falhas"])


def test_inbox_protect_reads_relative_boxes(tmp_path):
    import json as _json

    from src.application.services import daily_cover_flow as flow

    folder = tmp_path / "cover_inbox" / "VIDPROT0001"
    folder.mkdir(parents=True)
    (folder / "protect.json").write_text(
        _json.dumps({"boxes": [[0.6, 0.05, 0.9, 0.25]]}), encoding="utf-8"
    )

    assert flow.inbox_protect(tmp_path, "VIDPROT0001") == [[0.6, 0.05, 0.9, 0.25]]
    assert flow.inbox_protect(tmp_path, "OUTRO000001") is None


def test_auto_generation_off_never_draws_a_cover(tmp_path):
    import asyncio

    from src.application.services import daily_cover_flow as flow

    class _NeverCalled:
        name = "fake"

        async def is_available(self):
            raise AssertionError("no model may draw the cover when auto generation is off")

    result = asyncio.run(
        flow.prepare_covers(
            tmp_path,
            audit_doc={
                "videos": {
                    "VIDAUTO0001": {"format": "live", "style": "manual_out30", "views_28d": 9}
                }
            },
            videos_by_id={
                "VIDAUTO0001": {
                    "id": "VIDAUTO0001",
                    "title": "Arma Reforger ao vivo",
                    "format": "live",
                }
            },
            providers=[_NeverCalled()],
            fetch_cover=lambda video: _png(7),
            channel_id="UC123",
            out_dir=tmp_path / "cover_packages",
            auto_generate=False,
        )
    )

    assert result["pacotes"] == []
    assert any("aguardando a imagem do Gemini" in row["motivo"] for row in result["falhas"])
    assert (tmp_path / "cover_inbox" / "VIDAUTO0001" / "prompt.md").is_file()


# --- jogo do canal, letreiro pelo título e lote sem letreiro repetido ---------------

GHOST_TITLE = (
    "Tática total em Tom Clancy's Ghost Recon® Wildlands: Desestabilização da Segurança do Cartel!"
)
NFS_TITLE = "Perdi tudo no Need for Speed Heat. Bora recuperar!!!"


def test_belongs_to_game_pelo_nome_do_jogo():
    assert belongs_to_game("Arma Reforger ao vivo", "Arma Reforger")
    assert belongs_to_game("ARMA REFORGER PS5: Operação", "Arma Reforger")
    assert belongs_to_game(GHOST_TITLE, "Ghost Recon")
    assert belongs_to_game(NFS_TITLE, "Need for Speed Heat")
    assert not belongs_to_game(GHOST_TITLE, "Arma Reforger")
    assert not belongs_to_game(NFS_TITLE, "Arma Reforger")


def test_belongs_to_game_titulo_vazio_e_falso():
    assert belongs_to_game("", "Arma Reforger") is False
    assert belongs_to_game("   ", "Arma Reforger") is False


def test_belongs_to_game_erro_no_template_usa_so_o_nome(monkeypatch):
    class _Quebrado:
        @staticmethod
        def load():
            raise RuntimeError("yaml quebrado")

    monkeypatch.setattr(flow_module, "SeriesTemplates", _Quebrado)

    assert belongs_to_game("Arma Reforger ao vivo", "Arma Reforger")
    assert not belongs_to_game("Operação no Texas", "Arma Reforger")


def test_title_headline_linha2_com_uma_palavra():
    assert title_headline(
        "DEFESA DA AMAZÔNIA! EXÉRCITO BR vs USA no ARMA REFORGER (Gameplay PS5 4K).",
        "Arma Reforger",
    ) == ("DEFESA DA", "AMAZÔNIA")


def test_title_headline_pula_trecho_vazio_e_junta_sigla_curta():
    assert title_headline(
        "Arma Reforger PS5: Gameplay realismo em servidor br! (ao vivo)", "Arma Reforger"
    ) == ("REALISMO EM", "SERVIDOR BR")


def test_title_headline_sem_palavras_uteis_e_none():
    assert title_headline("Arma Reforger", "Arma Reforger") is None
    assert title_headline("Arma Reforger ao vivo", "Arma Reforger") is None


def test_title_headline_limita_linha1_a_cinco_palavras():
    assert title_headline(
        "Arma Reforger: um dois três quatro cinco seis sete", "Arma Reforger"
    ) == ("UM DOIS TRÊS QUATRO CINCO", "SEIS SETE")
    # cinco palavras ou mais: o par final fica junto na linha grande
    assert title_headline(
        "Arma Reforger PS5: Avanço entre fumaça e visão noturna (4k)", "Arma Reforger"
    ) == ("AVANÇO ENTRE FUMAÇA E", "VISÃO NOTURNA")
    # oito palavras úteis: o trecho não serve e não há outro trecho
    oito = "Arma Reforger: um dois três quatro cinco seis sete oito"
    assert title_headline(oito, "Arma Reforger") is None


async def test_prepare_covers_outro_jogo_nao_ocupa_vaga(tmp_path: Path):
    provider = FakeProvider()
    doc = _audit_doc(
        ("ghost", _row("ghost", views=50)),
        ("nfs", _row("nfs", views=40)),
        ("arma", _row("arma", views=10)),
    )
    videos = {
        "ghost": _video_meta("ghost", title=GHOST_TITLE),
        "nfs": _video_meta("nfs", title=NFS_TITLE),
        "arma": _video_meta("arma", title="Arma Reforger ao vivo"),
    }

    result = await prepare_covers(
        tmp_path,
        audit_doc=doc,
        videos_by_id=videos,
        providers=[provider],
        fetch_cover=lambda video: _png(5),
        channel_id="UC",
        quantity=1,
        out_dir=tmp_path / "pk",
    )

    assert [p["video_id"] for p in result["pacotes"]] == ["arma"]
    # com quantity=1 só o primeiro da lista sem filtro é relatado (o nfs fica fora do relatório)
    assert result["falhas"] == [{"video_id": "ghost", "motivo": OUTRO_JOGO_MOTIVO}]
    assert provider.calls == 1
    assert not (tmp_path / "cover_inbox" / "ghost").exists()
    assert not (tmp_path / "pk" / "ghost").exists()

    # com quantity maior, os dois de outro jogo aparecem como falha
    result_all = await prepare_covers(
        tmp_path / "todos",
        audit_doc=doc,
        videos_by_id=videos,
        providers=[FakeProvider()],
        fetch_cover=lambda video: _png(5),
        channel_id="UC",
        quantity=3,
        out_dir=tmp_path / "todos" / "pk",
        auto_generate=False,
    )
    motivos = {row["video_id"]: row["motivo"] for row in result_all["falhas"]}
    assert motivos["ghost"] == OUTRO_JOGO_MOTIVO
    assert motivos["nfs"] == OUTRO_JOGO_MOTIVO
    assert "aguardando a imagem do Gemini" in motivos["arma"]


async def test_prepare_one_recusa_outro_jogo_sem_escrever_nada(tmp_path: Path):
    provider = FakeProvider()

    package, motivo = await _prepare_one(
        video=_video_meta("ghost", title=GHOST_TITLE),
        before_style="manual_out30",
        previous=_png(900, (80, 45)),
        storage=tmp_path,
        root=tmp_path / "pk",
        providers=[provider],
        channel_id="UC",
        game="Arma Reforger",
        platform="PS5",
        avoid=[],
        recent_hashes=[],
    )

    assert package is None and motivo == OUTRO_JOGO_MOTIVO
    assert provider.calls == 0
    assert not (tmp_path / "pk" / "ghost").exists()
    assert not (tmp_path / "cover_inbox" / "ghost").exists()


async def test_letreiro_vem_do_titulo_quando_ele_rende(tmp_path: Path):
    await prepare_covers(
        tmp_path,
        audit_doc=_audit_doc(("v1", _row("v1", views=5))),
        videos_by_id={"v1": _video_meta("v1", title="Arma Reforger: Operação no Texas ao vivo")},
        providers=[FakeProvider()],
        fetch_cover=lambda video: _png(5),
        channel_id="UC",
        out_dir=tmp_path / "pk",
        auto_generate=False,
    )

    context = json.loads((tmp_path / "pk" / "v1" / "inbox.json").read_text("utf-8"))
    assert (context["copy"]["linha1"], context["copy"]["linha2"]) == ("OPERAÇÃO NO", "TEXAS")


async def test_letreiros_do_banco_nao_repetem_no_lote(tmp_path: Path):
    # títulos sem letreiro útil: o banco escolhe; no mesmo lote o segundo não pode repetir o primeiro
    doc = _audit_doc(("a", _row("a", views=30)), ("b", _row("b", views=20)))
    videos = {
        "a": _video_meta("a", title="Arma Reforger ao vivo"),
        "b": _video_meta("b", title="Arma Reforger ao vivo"),
    }

    result = await prepare_covers(
        tmp_path,
        audit_doc=doc,
        videos_by_id=videos,
        providers=[FakeProvider()],
        fetch_cover=lambda video: _png(5),
        channel_id="UC",
        out_dir=tmp_path / "pk",
        auto_generate=False,
    )

    assert result["pacotes"] == []
    assert all("aguardando a imagem do Gemini" in row["motivo"] for row in result["falhas"])
    copies = {}
    for vid in ("a", "b"):
        context = json.loads((tmp_path / "pk" / vid / "inbox.json").read_text(encoding="utf-8"))
        copy = context["copy"]
        prompt_md = (tmp_path / "cover_inbox" / vid / "prompt.md").read_text(encoding="utf-8")
        assert prompt_md.count("## Prompt") == 1
        copies[vid] = (copy["linha1"], copy["linha2"])
    assert copies["a"] != copies["b"]


async def test_prepare_one_gt7_sem_gpnvg_e_cena_do_titulo(tmp_path: Path):
    """Spec 018 (T4): GT7 takes its own universe, the title's scene and no GPNVG-18 reference."""
    nvg = tmp_path / "reference_assets" / "nvg_gpnvg18"
    nvg.mkdir(parents=True)
    (nvg / "sheet.png").write_bytes(_png(42))

    async def run(video_id: str, title: str, game: str):
        return await _prepare_one(
            video=_video_meta(video_id, title=title),
            before_style="manual_out30",
            previous=_png(900, (80, 45)),
            storage=tmp_path,
            root=tmp_path / "pk",
            providers=[],
            channel_id="UC",
            game=game,
            platform="PS5",
            avoid=[],
            recent_hashes=[],
        )

    await run("gt7", "Gran Turismo 7: chuva na Nordschleife", "Gran Turismo 7")
    gt7 = (tmp_path / "cover_inbox" / "gt7" / "prompt.md").read_text(encoding="utf-8")
    body = gt7.split("NÃO inclua:")[0]
    assert "GRAN TURISMO 7" in gt7 and "carro na pista molhada de chuva" in body
    assert "GPNVG" not in body and "soldado" not in body.lower()
    assert not (tmp_path / "cover_inbox" / "gt7" / "referencia.png").exists()

    await run("arma", "Arma Reforger: operação ao vivo", "Arma Reforger")
    arma = (tmp_path / "cover_inbox" / "arma" / "prompt.md").read_text(encoding="utf-8")
    assert "GPNVG-18" in arma and "ARMA REFORGER" in arma
    assert (tmp_path / "cover_inbox" / "arma" / "referencia.png").is_file()


# --- letreiro curto, --videos e --estilo (spec 018, T14 e T15) ------------------------


def test_short_headline_papel_lugar_pergunta_e_banco():
    game = "Arma Reforger"
    short = flow_module.short_headline
    assert (
        short(
            "Arma Reforger: Operação noturna numa base: na luneta com visão noturna, você atiraria?",
            game,
        )
        == "SNIPER"
    )
    assert short("Arma Reforger: tanques na vila", game) == "BLINDADO"
    assert short("Arma Reforger: helicóptero de transporte", game) == "HELICÓPTERO"
    assert short("Arma Reforger: Selva da Amazônia noturna", game) == "AMAZÔNIA"
    assert short("Arma Reforger: Você aguentaria?", game) == "VOCÊ AGUENTARIA?"
    assert short("Arma Reforger: Operação Relâmpago PS5", game) == "OPERAÇÃO RELÂMPAGO"
    assert short("Arma Reforger", game) is None


async def test_video_ids_prepara_os_pedidos_mesmo_no_padrao(tmp_path: Path):
    doc = _audit_doc(
        ("v1", _row("v1", views=5, style=STYLE_VERSION)),
        ("v2", _row("v2", views=50)),
    )
    title = "Arma Reforger: Operação no Texas ao vivo"
    videos = {"v1": _video_meta("v1", title=title), "v2": _video_meta("v2", title=title)}

    result = await prepare_covers(
        tmp_path,
        audit_doc=doc,
        videos_by_id=videos,
        providers=[FakeProvider()],
        fetch_cover=lambda video: _png(5),
        channel_id="UC",
        out_dir=tmp_path / "pk",
        auto_generate=False,
        video_ids=["v1"],
    )

    assert result["quantidade_pedida"] == 1
    assert (tmp_path / "cover_inbox" / "v1" / "prompt.md").is_file()
    assert not (tmp_path / "cover_inbox" / "v2").exists()
    assert [row["video_id"] for row in result["falhas"]] == ["v1"]
    assert "aguardando a imagem do Gemini" in result["falhas"][0]["motivo"]


async def test_video_ids_mantem_os_filtros_de_jogo_e_de_short(tmp_path: Path):
    doc = _audit_doc(("a", _row("a")), ("s1", _row("s1", fmt="short")))
    videos = {
        "a": _video_meta("a", title="Gran Turismo 7: chuva na Nordschleife"),
        "s1": _video_meta("s1", fmt="short", title="Arma Reforger: corte"),
    }

    result = await prepare_covers(
        tmp_path,
        audit_doc=doc,
        videos_by_id=videos,
        providers=[FakeProvider()],
        fetch_cover=lambda video: _png(5),
        channel_id="UC",
        out_dir=tmp_path / "pk",
        auto_generate=False,
        video_ids=["a", "s1"],
    )

    assert result["pacotes"] == []
    motivos = {row["video_id"]: row["motivo"] for row in result["falhas"]}
    assert motivos["a"] == flow_module.OUTRO_JOGO_MOTIVO
    assert "s1" in motivos and not (tmp_path / "cover_inbox" / "s1").exists()


async def test_estilo_estudo_gera_pacote_com_style_version_e_pattern(tmp_path: Path):
    _inbox_video(tmp_path, "v1", _png(10, (1600, 900)))
    title = "Arma Reforger: Operação noturna numa base: na luneta com visão noturna, você atiraria?"

    result = await prepare_covers(
        tmp_path,
        audit_doc=_audit_doc(("v1", _row("v1", views=5))),
        videos_by_id={"v1": _video_meta("v1", title=title)},
        providers=[],
        fetch_cover=lambda video: _png(5),
        channel_id="UC",
        out_dir=tmp_path / "pk",
        video_ids=["v1"],
        style="estudo_018",
    )

    assert result["status"] == "PREPARADO", result
    body = json.loads(Path(result["pacotes"][0]["package_path"]).read_text(encoding="utf-8"))
    assert body["style_version"] == "estudo_018"
    assert body["pattern_id"] == "cover:estudo_018"
    assert "cena de DIA" in body["prompt"] and 'letreiro: "SNIPER"' in body["prompt"]
    context = json.loads((tmp_path / "pk" / "v1" / "inbox.json").read_text(encoding="utf-8"))
    assert context["style"] == "estudo_018"
    assert context["copy"]["linha1"] == "" and context["copy"]["linha2"] == "SNIPER"
    assert context["copy"]["clima"] == "dia_destruido"


async def test_padrao_sem_estilo_nao_marca_pattern_nem_muda_style_version(tmp_path: Path):
    _inbox_video(tmp_path, "v1", _png(10, (1600, 900)))
    result = await prepare_covers(
        tmp_path,
        audit_doc=_audit_doc(("v1", _row("v1", views=5))),
        videos_by_id={"v1": _video_meta("v1", title="Arma Reforger: Operação no Texas ao vivo")},
        providers=[],
        fetch_cover=lambda video: _png(5),
        channel_id="UC",
        out_dir=tmp_path / "pk",
    )

    body = json.loads(Path(result["pacotes"][0]["package_path"]).read_text(encoding="utf-8"))
    assert body["style_version"] == STYLE_VERSION
    assert "pattern_id" not in body


async def test_estilo_desconhecido_levanta_antes_de_qualquer_escrita(tmp_path: Path):
    with pytest.raises(ValueError, match="unknown cover style"):
        await prepare_covers(
            tmp_path,
            audit_doc=_audit_doc(("v1", _row("v1"))),
            videos_by_id={"v1": _video_meta("v1")},
            providers=[],
            fetch_cover=lambda video: _png(5),
            channel_id="UC",
            out_dir=tmp_path / "pk",
            style="estilo_inexistente",
        )
    assert not (tmp_path / "pk").exists()


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("ARMA REFORGER PS5: O CAOS REALISTA NO SERVIDOR BRASILEIRO! (Gameplay PT-BR)", "CAOS!"),
        (
            "Corte - Gameplay na live , combate com apoio de artilharia e aéreo . Arma reforger",
            "ARTILHARIA",
        ),
        ("ACERTARAM DOIS E O COMBATE VIROU GUERRILHA! Arma Reforger PS5 Gameplay", "GUERRILHA!"),
        ("Operação Pôr do Sol: Tática e Ação Intensa no ARMA Reforger MILSIM", "PÔR DO SOL"),
    ],
)
def test_short_headline_prefere_um_fato_do_titulo(title, expected):
    from src.application.services.daily_cover_flow import short_headline

    assert short_headline(title, "Arma Reforger") == expected


async def test_preparar_capas_sem_estilo_usa_o_estilo_do_perfil(tmp_path: Path, monkeypatch):
    """Spec 018 (T16): sem --estilo, prepare_covers usa thumbnail.estilo do perfil (Arma Reforger)."""
    import yaml

    from src.application.services import channel_profile

    root = Path(__file__).resolve().parents[2]
    data = yaml.safe_load(
        (root / "config/channels/berto-rcsb-plays.yaml").read_text(encoding="utf-8")
    )
    data["thumbnail"]["estilo"] = "estudo_018"
    profile = tmp_path / "perfil-estudo.yaml"
    profile.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    monkeypatch.setenv("CHANNEL_PROFILE", str(profile))
    channel_profile._load_cached.cache_clear()

    _inbox_video(tmp_path, "v1", _png(10, (1600, 900)))
    title = "Arma Reforger: Operação noturna numa base: na luneta com visão noturna, você atiraria?"
    result = await prepare_covers(
        tmp_path,
        audit_doc=_audit_doc(("v1", _row("v1", views=5))),
        videos_by_id={"v1": _video_meta("v1", title=title)},
        providers=[],
        fetch_cover=lambda video: _png(5),
        channel_id="UC",
        out_dir=tmp_path / "pk",
        video_ids=["v1"],
    )

    assert result["status"] == "PREPARADO", result
    body = json.loads(Path(result["pacotes"][0]["package_path"]).read_text(encoding="utf-8"))
    assert body["style_version"] == "estudo_018" and body["pattern_id"] == "cover:estudo_018"
    assert "cena de DIA" in body["prompt"]


async def test_prepare_covers_sem_pacote_e_so_aguardando_o_gemini_nao_e_falha(tmp_path: Path):
    doc = _audit_doc(("arma", _row("arma")))
    videos = {"arma": _video_meta("arma", title="Arma Reforger PS5: patrulha na neve")}

    result = await prepare_covers(
        tmp_path,
        audit_doc=doc,
        videos_by_id=videos,
        providers=[FakeProvider()],
        fetch_cover=lambda video: _png(5),
        channel_id="UC",
        out_dir=tmp_path / "pk",
        auto_generate=False,
    )

    assert result["status"] == "AGUARDANDO_GEMINI"
    assert result["pacotes"] == []


async def test_prepare_covers_erro_de_geracao_continua_falhou(tmp_path: Path):
    doc = _audit_doc(("arma", _row("arma")))
    videos = {"arma": _video_meta("arma", title="Arma Reforger PS5: patrulha na neve")}

    result = await prepare_covers(
        tmp_path,
        audit_doc=doc,
        videos_by_id=videos,
        providers=[FakeProvider(fail=True)],
        fetch_cover=lambda video: _png(5),
        channel_id="UC",
        out_dir=tmp_path / "pk",
        auto_generate=True,
    )

    assert result["status"] == "FALHOU"


# --- letreiro do estilo estudo_018 sem "as duas palavras mais longas" (spec 018, T32) --------


class _FakeTextLLM:
    """IA de texto falsa: devolve as variantes dadas (ou levanta) e guarda os prompts."""

    def __init__(self, variantes: list[str] | None = None, error: Exception | None = None):
        self.variantes = variantes or []
        self.error = error
        self.prompts: list[str] = []

    async def generate(self, prompt, *, metadata=None):
        self.prompts.append(prompt)
        if self.error is not None:
            raise self.error
        return {"json": {"variantes": self.variantes}}


_TITULO_SEM_TABELA = "Arma Reforger: Operação Relâmpago PS5"


def test_owner_letreiros_do_arquivo_real_passam_no_check_natural():
    from src.application.services import natural_text

    letreiros = flow_module.owner_letreiros()

    assert letreiros == {
        "IIlNAPaNtqA": "MILSIM DE VERDADE",
        "THgi8Bw-tHI": "MILSIM NO CONSOLE",
        "FJLg3XSqW9Y": "REALISMO COM MODS",
        "BSbaTt_8j3Y": "SOB ATAQUE NO TORREÃO",
    }
    for texto in letreiros.values():
        assert natural_text.check_natural(texto, "capa") == [], texto


def test_owner_letreiros_arquivo_ausente_devolve_vazio(tmp_path: Path):
    assert flow_module.owner_letreiros(tmp_path / "nao_existe.yaml") == {}


async def test_estudo_letreiro_arquivo_do_dono_vence_tabela_e_ia(tmp_path: Path):
    llm = _FakeTextLLM(["SEGURA ESSA POSIÇÃO!"])

    texto = await flow_module.estudo_letreiro(
        "v1",
        "Arma Reforger: tanques na vila",
        "Arma Reforger",
        text_llm=llm,
        letreiros={"v1": "MILSIM DE VERDADE"},
    )

    assert texto == "MILSIM DE VERDADE"
    assert llm.prompts == []


async def test_estudo_letreiro_tabela_vem_antes_da_ia():
    llm = _FakeTextLLM(["SEGURA ESSA POSIÇÃO!"])

    texto = await flow_module.estudo_letreiro(
        "v1", "Arma Reforger: tanques na vila", "Arma Reforger", text_llm=llm, letreiros={}
    )

    assert texto == "BLINDADO"
    assert llm.prompts == []


async def test_estudo_letreiro_sem_tabela_usa_a_ia_com_capa():
    llm = _FakeTextLLM(["Segura essa posição!", "Não esperava essa."])

    texto = await flow_module.estudo_letreiro(
        "v1", _TITULO_SEM_TABELA, "Arma Reforger", text_llm=llm, letreiros={}
    )

    assert texto == "SEGURA ESSA POSIÇÃO!"
    assert len(llm.prompts) == 1


async def test_estudo_letreiro_ia_falha_cai_no_banco_sem_vazar_erro_nem_palavras_longas():
    from src.application.services import natural_text

    llm = _FakeTextLLM(error=RuntimeError("segredo-do-provedor"))

    texto = await flow_module.estudo_letreiro(
        "v1", _TITULO_SEM_TABELA, "Arma Reforger", text_llm=llm, letreiros={}
    )

    frases_do_banco = {f.upper() for frases in natural_text.HUMAN_BANK.values() for f in frases}
    assert texto in frases_do_banco
    assert texto != "OPERAÇÃO RELÂMPAGO"
    assert "segredo" not in texto


async def test_estudo_letreiro_sem_ia_e_sem_tabela_vai_ao_banco():
    from src.application.services import natural_text

    texto = await flow_module.estudo_letreiro(
        "v1", _TITULO_SEM_TABELA, "Arma Reforger", text_llm=None, letreiros={}
    )

    frases_do_banco = {f.upper() for frases in natural_text.HUMAN_BANK.values() for f in frases}
    assert texto in frases_do_banco
    assert texto != "OPERAÇÃO RELÂMPAGO"


def test_short_headline_sem_fallback_devolve_none_mas_o_padrao_nao_muda():
    short = flow_module.short_headline
    assert short(_TITULO_SEM_TABELA, "Arma Reforger", longest_fallback=False) is None
    assert short(_TITULO_SEM_TABELA, "Arma Reforger") == "OPERAÇÃO RELÂMPAGO"
    assert short("Arma Reforger: Operação Relâmpago?", "Arma Reforger", longest_fallback=False) == (
        "OPERAÇÃO RELÂMPAGO?"
    )


async def test_prepare_covers_estudo_letreiro_do_dono_no_pacote(tmp_path: Path):
    _inbox_video(tmp_path, "IIlNAPaNtqA", _png(10, (1600, 900)))
    llm = _FakeTextLLM(["SEGURA ESSA POSIÇÃO!"])

    result = await prepare_covers(
        tmp_path,
        audit_doc=_audit_doc(("IIlNAPaNtqA", _row("IIlNAPaNtqA", views=5))),
        videos_by_id={"IIlNAPaNtqA": _video_meta("IIlNAPaNtqA", title=_TITULO_SEM_TABELA)},
        providers=[],
        fetch_cover=lambda video: _png(5),
        channel_id="UC",
        out_dir=tmp_path / "pk",
        video_ids=["IIlNAPaNtqA"],
        style="estudo_018",
        text_llm=llm,
    )

    assert result["status"] == "PREPARADO", result
    context = json.loads(
        (tmp_path / "pk" / "IIlNAPaNtqA" / "inbox.json").read_text(encoding="utf-8")
    )
    assert context["copy"]["linha2"] == "MILSIM DE VERDADE"
    assert llm.prompts == []


async def test_prepare_covers_estudo_sem_tabela_usa_ia_passada(tmp_path: Path):
    _inbox_video(tmp_path, "v1", _png(10, (1600, 900)))
    llm = _FakeTextLLM(["SEGURA ESSA POSIÇÃO!"])

    result = await prepare_covers(
        tmp_path,
        audit_doc=_audit_doc(("v1", _row("v1", views=5))),
        videos_by_id={"v1": _video_meta("v1", title=_TITULO_SEM_TABELA)},
        providers=[],
        fetch_cover=lambda video: _png(5),
        channel_id="UC",
        out_dir=tmp_path / "pk",
        video_ids=["v1"],
        style="estudo_018",
        text_llm=llm,
    )

    assert result["status"] == "PREPARADO", result
    context = json.loads((tmp_path / "pk" / "v1" / "inbox.json").read_text(encoding="utf-8"))
    assert context["copy"]["linha2"] == "SEGURA ESSA POSIÇÃO!"
    assert context["copy"]["linha1"] == ""
    assert len(llm.prompts) == 1


async def test_prepare_covers_estilo_antigo_ignora_o_letreiro_novo(tmp_path: Path):
    """Sem style, nada do estudo muda: a IA passada não é chamada."""
    _inbox_video(tmp_path, "v1", _png(10, (1600, 900)))
    llm = _FakeTextLLM(["SEGURA ESSA POSIÇÃO!"])

    result = await prepare_covers(
        tmp_path,
        audit_doc=_audit_doc(("v1", _row("v1", views=5))),
        videos_by_id={"v1": _video_meta("v1", title=_TITULO_SEM_TABELA)},
        providers=[],
        fetch_cover=lambda video: _png(5),
        channel_id="UC",
        out_dir=tmp_path / "pk",
        video_ids=["v1"],
        text_llm=llm,
    )

    assert result["status"] == "PREPARADO", result
    assert llm.prompts == []
    body = json.loads(Path(result["pacotes"][0]["package_path"]).read_text(encoding="utf-8"))
    assert "pattern_id" not in body
