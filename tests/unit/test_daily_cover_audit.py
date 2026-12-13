"""Auditoria de capas (spec 017, T2.1). Imagens sintéticas; nada sai de tmp_path."""

from __future__ import annotations

import hashlib
import io
import json
import random
from datetime import UTC, datetime

import pytest
from PIL import Image

from src.application.services.daily_cover_audit import (
    COVER_STYLES,
    STYLE_VERSION,
    CoverAudit,
)

FIXED = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)


def _noise(seed: int, size: tuple[int, int] = (64, 36)) -> bytes:
    """Ruído com semente: dhash distinto por semente, determinístico."""
    rnd = random.Random(seed)
    width, height = size
    img = Image.new("RGB", size)
    img.putdata(
        [
            (rnd.randrange(256), rnd.randrange(256), rnd.randrange(256))
            for _ in range(width * height)
        ]
    )
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def _same_pixels_as_bmp(seed: int) -> bytes:
    """Mesmos pixels de _noise(seed), outro formato: sha diferente, dhash igual."""
    img = Image.open(io.BytesIO(_noise(seed)))
    buf = io.BytesIO()
    img.save(buf, "BMP")
    return buf.getvalue()


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def approved_dir(tmp_path):
    folder = tmp_path / "approved"
    folder.mkdir()
    Image.open(io.BytesIO(_noise(1))).save(folder / "01_ref.webp", "WEBP", lossless=True)
    return folder


@pytest.fixture
def audit(tmp_path, approved_dir):
    return CoverAudit(
        path=tmp_path / "channel_inventory" / "covers.json",
        approved_dir=approved_dir,
        clock=lambda: FIXED,
    )


# --- classify ---------------------------------------------------------------


def test_classify_attestation_wins_when_sha_matches(audit):
    data = _noise(2)
    applied = {"sha256": _sha(data), "style_version": STYLE_VERSION, "order_id": "o1"}
    assert audit.classify(image_bytes=data, applied=applied, judge_label="manual_out30") == (
        "spec014",
        "attestation",
        1.0,
    )


def test_classify_attestation_needs_matching_sha_and_version(audit):
    data = _noise(2)
    wrong_sha = {"sha256": "0" * 64, "style_version": STYLE_VERSION}
    wrong_version = {"sha256": _sha(data), "style_version": "spec002"}
    assert audit.classify(image_bytes=data, applied=wrong_sha)[1] != "attestation"
    assert audit.classify(image_bytes=data, applied=wrong_version)[1] != "attestation"


def test_classify_judge_label_when_no_attestation(audit):
    data = _noise(2)
    assert audit.classify(image_bytes=data, applied=None, judge_label="quadro_automatico") == (
        "quadro_automatico",
        "judge",
        0.7,
    )


def test_classify_ignores_judge_label_outside_styles(audit):
    assert audit.classify(image_bytes=_noise(2), applied=None, judge_label="inventado") == (
        "desconhecido",
        "hash",
        0.0,
    )


def test_classify_near_hash_is_spec014_even_with_other_encoding(audit):
    # Mesmos pixels da capa aprovada, outro arquivo: o sha não bate, o hash bate.
    assert audit.classify(image_bytes=_same_pixels_as_bmp(1), applied=None) == (
        "spec014",
        "hash",
        0.6,
    )


def test_classify_unknown_cover(audit):
    assert audit.classify(image_bytes=_noise(2), applied=None) == ("desconhecido", "hash", 0.0)


def test_classify_undecodable_bytes_are_unknown(audit):
    assert audit.classify(image_bytes=b"nao e imagem", applied=None) == (
        "desconhecido",
        "hash",
        0.0,
    )


def test_approved_hashes_reads_webp_and_caches(audit, approved_dir):
    first = audit.approved_hashes()
    assert len(first) == 1 and len(first[0]) == 64
    Image.open(io.BytesIO(_noise(3))).save(approved_dir / "02_ref.webp", "WEBP", lossless=True)
    assert audit.approved_hashes() == first  # cache em memória


def test_cover_styles_contract():
    assert COVER_STYLES == (
        "spec014",
        "manual_out30",
        "molde_spec002",
        "quadro_automatico",
        "desconhecido",
    )
    assert STYLE_VERSION == "spec014"


# --- audit ------------------------------------------------------------------


def _videos():
    return [
        {
            "id": "v1",
            "format": "video",
            "published_at": "2026-11-01T10:00:00Z",
            "views_28d": 120,
            "title": "a",
        },
        {
            "id": "v2",
            "format": "live",
            "published_at": "2026-11-05T10:00:00Z",
            "views_28d": None,
            "title": "b",
        },
        {
            "id": "v3",
            "format": "short",
            "published_at": "2026-11-06T10:00:00Z",
            "views_28d": 900,
            "title": "c",
        },
    ]


def test_audit_classifies_writes_and_skips_judge_when_hash_matches(audit, tmp_path):
    covers = {"v1": _noise(1), "v2": _noise(2), "v3": None}
    judged = []

    def judge(image):
        judged.append(image)
        return "manual_out30"

    doc = audit.audit(_videos(), lambda v: covers[v["id"]], judge)

    entries = doc["videos"]
    assert entries["v1"]["style"] == "spec014" and entries["v1"]["style_source"] == "hash"
    assert len(entries["v1"]["cover_dhash"]) == 64
    assert entries["v2"]["style"] == "manual_out30" and entries["v2"]["style_source"] == "judge"
    assert judged == [covers["v2"]]  # juiz só para a capa sem atestado nem hash
    assert (
        entries["v3"]["style"] == "desconhecido" and entries["v3"]["style_source"] == "fetch_failed"
    )
    assert entries["v3"]["cover_dhash"] is None and entries["v3"]["style_confidence"] == 0.0

    on_disk = json.loads(
        (tmp_path / "channel_inventory" / "covers.json").read_text(encoding="utf-8")
    )
    assert on_disk["version"] == 1
    assert on_disk["audited_at"] == FIXED.isoformat()
    assert on_disk["videos"] == entries


def test_audit_keeps_missing_views_as_none(audit):
    doc = audit.audit(_videos(), lambda v: _noise(2))
    assert doc["videos"]["v2"]["views_28d"] is None
    assert doc["videos"]["v2"]["format"] == "live"
    assert doc["videos"]["v2"]["published_at"] == "2026-11-05T10:00:00Z"


def test_audit_without_judge_leaves_unknown(audit):
    doc = audit.audit([_videos()[1]], lambda v: _noise(2))
    assert doc["videos"]["v2"]["style"] == "desconhecido"


def test_audit_keeps_applied_and_attests_on_next_run(audit):
    covers = {"v1": _noise(2), "v2": _noise(3), "v3": None}
    audit.audit(_videos(), lambda v: covers[v["id"]])
    audit.mark_applied(
        "v1", sha256=_sha(covers["v1"]), order_id="ordem-1", at="2026-12-10T09:00:00"
    )

    doc = audit.audit(_videos(), lambda v: covers[v["id"]])

    assert doc["videos"]["v1"]["applied"]["order_id"] == "ordem-1"
    assert doc["videos"]["v1"]["style"] == "spec014"
    assert doc["videos"]["v1"]["style_source"] == "attestation"


def test_audit_keeps_videos_not_in_this_run(audit):
    audit.audit([_videos()[0]], lambda v: _noise(2))
    doc = audit.audit([_videos()[1]], lambda v: _noise(2))
    assert set(doc["videos"]) == {"v1", "v2"}


# --- save / load ------------------------------------------------------------


def test_save_load_round_trip(audit):
    audit.save({"videos": {"x": {"format": "video", "views_28d": None, "style": "desconhecido"}}})
    loaded = audit.load()
    assert loaded["videos"] == {
        "x": {"format": "video", "views_28d": None, "style": "desconhecido"}
    }
    assert loaded["version"] == 1
    assert loaded["audited_at"] == FIXED.isoformat()


def test_load_missing_file_is_empty(audit):
    assert audit.load()["videos"] == {}


def test_load_corrupt_file_moves_to_corrupt_and_starts_empty(audit, tmp_path):
    path = tmp_path / "channel_inventory" / "covers.json"
    path.parent.mkdir(parents=True)
    path.write_text("{nao e json", encoding="utf-8")

    assert audit.load()["videos"] == {}
    assert not path.exists()
    assert path.with_name("covers.json.corrupt").read_text(encoding="utf-8") == "{nao e json"


def test_load_wrong_shape_counts_as_corrupt(audit, tmp_path):
    path = tmp_path / "channel_inventory" / "covers.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"videos": []}), encoding="utf-8")

    assert audit.load()["videos"] == {}
    assert path.with_name("covers.json.corrupt").exists()


# --- outdated ---------------------------------------------------------------


def _data():
    return {
        "videos": {
            "a": {"format": "video", "style": "desconhecido", "views_28d": 50},
            "b": {"format": "live", "style": "manual_out30", "views_28d": None},
            "c": {"format": "short", "style": "desconhecido", "views_28d": 999},
            "d": {"format": "live", "style": "spec014", "views_28d": 1000},
            "e": {"format": "live", "style": "desconhecido", "views_28d": 200},
        }
    }


def test_outdated_orders_by_views_none_last_and_skips_short_and_spec014(audit):
    ids = [row["video_id"] for row in audit.outdated(_data())]
    assert ids == ["e", "a", "b"]


def test_outdated_includes_short_when_asked(audit):
    ids = [row["video_id"] for row in audit.outdated(_data(), formats=("live", "video", "short"))]
    assert ids == ["c", "e", "a", "b"]


def test_outdated_limit(audit):
    rows = audit.outdated(_data(), limit=1)
    assert [row["video_id"] for row in rows] == ["e"]
    assert rows[0]["style"] == "desconhecido"


# --- mark_applied -----------------------------------------------------------


def test_mark_applied_records_attestation_fields(audit, tmp_path):
    audit.audit([_videos()[0]], lambda v: _noise(2))
    entry = audit.mark_applied("v1", sha256="a" * 64, order_id="ordem-9", at="2026-12-11T08:00:00")

    assert entry["style"] == "spec014"
    assert entry["applied"] == {
        "sha256": "a" * 64,
        "order_id": "ordem-9",
        "at": "2026-12-11T08:00:00",
        "style_version": "spec014",
    }
    reloaded = audit.load()["videos"]["v1"]
    assert reloaded["applied"] == entry["applied"]
    assert reloaded["format"] == "video"


def test_mark_applied_defaults_time_to_clock(audit):
    entry = audit.mark_applied("v9", sha256="b" * 64, order_id="ordem-2")
    assert entry["applied"]["at"] == FIXED.isoformat()
