from __future__ import annotations

import hashlib
import io
from pathlib import Path

from PIL import Image, ImageDraw

from src.application.services.daily_thumbnail_benchmarks import (
    collect_thumbnail_benchmarks,
    thumbnail_comparison,
)
from src.application.services.daily_visuals import (
    analyze_visual_references,
    build_daily_prompts,
    validate_daily_art,
)


def test_build_daily_prompts_returns_three_grounded_copyable_variants(tmp_path: Path) -> None:
    refs = [tmp_path / "arma_reforger_anizay_incendio.png", tmp_path / "extra-reference.jpg"]
    result = build_daily_prompts(
        {
            "game": "Arma Reforger",
            "platform": "PS5",
            "map": "Anizay",
            "server": "J4CKASS",
            "reset": "20:00 BRT",
            "hook": "defend the town",
        },
        refs,
        evidence="The session plan confirms a town defense.",
    )

    assert result["kind"] == "live"
    assert [item["variant"] for item in result["prompts"]] == ["action", "tension", "objective"]
    for prompt in result["prompts"]:
        assert "Anizay" in prompt["prompt"]
        assert "defend the town" in prompt["prompt"]
        assert str(refs[0]) in prompt["prompt"] and str(refs[1]) in prompt["prompt"]
        assert "sem letras, logos" in prompt["prompt"]
        assert "logos oficiais PS5 e Arma Reforger juntas no alto à esquerda" in prompt["prompt"]
        assert "patch do Brasil" in prompt["prompt"]
        assert "fogo alaranjado distante opcional" in prompt["prompt"]


def test_prompts_are_portuguese_game_appropriate_and_short_safe(tmp_path: Path) -> None:
    horizontal = build_daily_prompts(
        {"game": "Gran Turismo 7", "platform": "PS5", "map": "Suzuka", "hook": "volta rápida"},
        [tmp_path / "gt7.png"],
        kind="video",
    )["prompts"][0]["prompt"]
    vertical = build_daily_prompts(
        {"game": "Gran Turismo 7", "platform": "PS5", "hook": "ultrapassagem"},
        [],
        kind="short",
    )["prompts"][0]["prompt"]

    assert "PORTUGUÊS DO BRASIL" in horizontal
    assert "carro identificável, pista" in horizontal
    assert "não use soldados, armas, combate" in horizontal
    assert "Reserve aproximadamente os 14% superiores e 22% inferiores" in vertical
    assert "Mantenha também a assinatura exata" in vertical


def test_validate_art_requires_hash_bound_explicit_human_attestation(tmp_path: Path) -> None:
    path = tmp_path / "art.png"
    Image.new("RGB", (1920, 1080), "navy").save(path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    attestation = {
        "sha256": digest,
        "reviewer": "owner",
        "quality_verified": True,
        "official_logos_verified": True,
        "signature_verified": True,
    }

    result = validate_daily_art(path, kind="live", context={"art_attestation": attestation})

    assert result["valid"] is True
    assert result["sha256"] == digest
    assert result["issues"] == []
    assert result["attestation"] == "supplied_hash_bound_review"


def test_validate_art_reports_missing_subjective_checks(tmp_path: Path) -> None:
    path = tmp_path / "art.png"
    Image.new("RGB", (1280, 720), "navy").save(path)

    result = validate_daily_art(path, kind="live", context={})

    # Technical checks pass, so valid: true; attestation warning recorded
    assert result["valid"] is True
    assert result["attested"] is False
    assert "art_attestation_required" in result["warnings"]
    assert result["issues"] == result["warnings"]  # only warnings, no hard failures


def test_validate_art_technical_failures_block_even_without_attestation(tmp_path: Path) -> None:
    path = tmp_path / "art.png"
    Image.new("RGB", (720, 1280), "navy").save(path)

    result = validate_daily_art(path, kind="live", context={})

    # Technical failure (aspect ratio) blocks publication
    assert result["valid"] is False
    assert "aspect_ratio_mismatch" in result["issues"]
    assert "art_attestation_required" in result["warnings"]


def test_validate_art_rejects_wrong_geometry_and_stale_attestation(tmp_path: Path) -> None:
    path = tmp_path / "art.png"
    Image.new("RGB", (720, 1280), "navy").save(path)
    attestation = {
        "sha256": "0" * 64,
        "reviewer": "owner",
        "quality_verified": True,
        "official_logos_verified": True,
        "signature_verified": True,
    }

    result = validate_daily_art(path, kind="live", context={"art_attestation": attestation})

    assert "aspect_ratio_mismatch" in result["issues"]
    assert "attestation_hash_mismatch" in result["issues"]


def test_validate_short_uses_vertical_minimum_and_upload_format_size_cap(tmp_path: Path) -> None:
    small = tmp_path / "small.jpg"
    Image.new("RGB", (360, 640), "navy").save(small)
    result = validate_daily_art(small, kind="short", context={})
    assert "resolution_below_minimum_720x1280" in result["issues"]

    oversized = tmp_path / "large.webp"
    Image.new("RGB", (1280, 720), "navy").save(oversized, format="WEBP", quality=100)
    # Ensure deterministic cap coverage independent of the encoder's compression.
    oversized.write_bytes(oversized.read_bytes() + (b"x" * 2_000_001))
    result = validate_daily_art(oversized, kind="live", context={})
    assert "unsupported_image_format_png_or_jpeg_required" in result["issues"]
    assert "image_exceeds_2000000_byte_upload_limit" in result["issues"]


def test_approved_reference_manifest_matches_source_hashes() -> None:
    root = Path(__file__).resolve().parents[2]
    paths = [
        root / "assets/thumbnail_references/arma_reforger_anizay_incendio.png",
        root / "assets/thumbnail_references/arma_reforger_operador_tempestade_poeira.png",
    ]

    manifest = analyze_visual_references(paths)

    assert all(item["approved"] for item in manifest["references"])
    assert all(item["sha256"] for item in manifest["references"])
    assert all(item["width"] >= 1280 and item["height"] >= 720 for item in manifest["references"])
    assert all(
        item["measured_visuals"]["luminance_contrast_span"] > 0 for item in manifest["references"]
    )
    assert all(item["measured_visuals"]["dominant_palette_rgb"] for item in manifest["references"])
    assert "resgate" in manifest["references"][0]["visual_map"]
    assert "poeira" in manifest["references"][1]["visual_map"]
    assert all(item["mobile_review"] for item in manifest["references"])
    assert all(
        item["measured_visuals"]["mobile_legibility"]["target_dimensions"] == [320, 180]
        for item in manifest["references"]
    )


def test_thumbnail_benchmark_binds_official_images_to_sampled_videos_and_reuses_results() -> None:
    image = Image.new("RGB", (180, 320), "black")
    draw = ImageDraw.Draw(image)
    for left in range(125, 180, 6):
        draw.rectangle((left, 0, left + 2, 319), fill="white")
    payload = io.BytesIO()
    image.save(payload, format="PNG")
    url = "https://i.ytimg.com/vi/VideoId0001/sddefault.jpg"
    research_date = "2026-11-24"
    fetched = []

    def fetch(source: str) -> bytes:
        fetched.append(source)
        return payload.getvalue()

    row = {
        "channel_id": "channel-one",
        "video_id": "VideoId0001",
        "format_evidence": {"format": "short"},
        "thumbnails": {
            "maxres": {"url": "https://i.ytimg.com/vi/WrongId0002/maxresdefault.jpg"},
            "standard": {"url": url},
        },
    }
    research = {
        "brazilian_references": [row],
        "international_references": [
            row,
            {
                "channel_id": "channel-two",
                "video_id": "WrongId0002",
                "thumbnail": "https://example.com/vi/WrongId0002/default.jpg",
            },
        ],
    }
    benchmark = collect_thumbnail_benchmarks(research, research_date=research_date, fetch=fetch)

    assert fetched == [url]
    assert benchmark["channel_count"] == 2
    assert benchmark["measured_count"] == 1
    assert benchmark["sample"][0]["sha256"] == hashlib.sha256(payload.getvalue()).hexdigest()
    assert benchmark["sample"][0]["measured_visuals"]["mobile_legibility"][
        "measured_dimensions"
    ] == [180, 320]
    assert benchmark["sample"][1]["reason"] == "official_thumbnail_url_missing"
    comparison = thumbnail_comparison(benchmark, kind="short")
    assert comparison["scope"] == "short"
    assert comparison["detail_column_counts"] == {"right": 1}

    prompts = build_daily_prompts(
        {"game": "Arma Reforger"}, [], kind="short", visual_comparison=comparison
    )
    assert "amostra pública (1)" in prompts["prompts"][0]["prompt"]
    assert "9:16 vertical" in prompts["prompts"][0]["prompt"]
    assert "BERTO RCSB PLAYS | J4CKASS" in prompts["prompts"][0]["prompt"]

    assert (
        collect_thumbnail_benchmarks(
            {**research, "visual_benchmarks": benchmark}, research_date=research_date, fetch=fetch
        )
        == benchmark
    )
    assert fetched == [url]


def test_prompt_families_and_approved_reference_derivation_are_explicit() -> None:
    root = Path(__file__).resolve().parents[2]
    refs = [
        root / "assets/thumbnail_references/arma_reforger_anizay_incendio.png",
        root / "assets/thumbnail_references/arma_reforger_operador_tempestade_poeira.png",
    ]

    for kind in ("live", "short", "cuts", "gameplay"):
        result = build_daily_prompts(
            {"game": "Arma Reforger", "platform": "PS5", "map": "Anizay"},
            refs,
            kind=kind,
        )
        assert result["kind"] == kind
        assert result["prompt_families"] == ["live", "short", "cuts", "gameplay"]
        assert len(result["prompts"]) == 3
        for item in result["prompts"]:
            assert "derive a linguagem visual" not in item["prompt"].lower()
            assert (
                "Combine a linguagem visual das duas referências aprovadas em conjunto"
                in item["prompt"]
            )
            assert "logos oficiais PS5 e Arma Reforger juntas no alto à esquerda" in item["prompt"]
            assert "patch do Brasil à direita" in item["prompt"]
            assert "PS5 e ARMA REFORGER" in item["prompt"]
            assert "BERTO RCSB PLAYS | J4CKASS" in item["prompt"]
