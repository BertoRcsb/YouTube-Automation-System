"""Fail-closed Shorts publication gate; this is not a content classifier."""

from __future__ import annotations

from typing import Any


def short_review_reasons(package: dict[str, Any]) -> list[str]:
    """Require explicit, version-bound editorial review and source-native framing.

    Measured activity, sampled events and transcript alone cannot establish a
    self-contained story. The daily renderer does not produce this attestation.
    """
    report = package.get("report") or {}
    quality = report.get("quality") or package.get("qc") or {}
    probe = quality.get("ffprobe") or {}
    source = quality.get("source_resolution")
    # A local JSON flag is not a trusted review. Until a reviewer/manifest
    # workflow binds the exact source, render and identity, always fail closed.
    reasons: list[str] = [
        "Fluxo confiável de revisão visual e identidade ainda não integrado; revisão manual necessária."
    ]
    rect = quality.get("gameplay_rect")
    if (
        quality.get("layout_mode") not in {"native_crop", "native_vertical"}
        or not isinstance(rect, dict)
        or any(type(rect.get(key)) is not int for key in ("x", "y", "width", "height"))
        or rect["x"] < 0
        or rect["y"] < 0
        or rect["width"] < 864
        or rect["height"] < 1536
        or rect["x"] + rect["width"] > 1080
        or rect["y"] + rect["height"] > 1920
    ):
        reasons.append(
            "Enquadramento nativo não comprovado ou letterbox severo; revisar região ativa."
        )
    if (
        not isinstance(source, (list, tuple))
        or len(source) != 2
        or not all(type(value) is int for value in source)
        or source[0] < 1080
        or source[1] < 1920
        or quality.get("upscaled") is not False
        or probe.get("width") != 1080
        or probe.get("height") != 1920
    ):
        reasons.append("Fonte não comprova recorte vertical nativo 1080x1920 sem upscale.")
    review = report.get("short_editorial_review")
    if not isinstance(review, dict):
        reasons.append(
            "Revisão integral de início, contexto, desfecho, título e enquadramento ausente."
        )
        return reasons
    for key in (
        "channel_id",
        "session_id",
        "candidate_id",
        "video_sha256",
        "source_sha256",
        "title",
        "description",
    ):
        if not package.get(key) or review.get(key) != package.get(key):
            reasons.append("Revisão editorial não corresponde à versão exata do conteúdo.")
            break
    if review.get("status") != "VERIFIED" or any(
        not isinstance(review.get(key), str) or not review[key].strip()
        for key in ("opening_evidence", "context_evidence", "payoff_evidence")
    ):
        reasons.append("Não há evidência editorial confirmada de início, contexto e desfecho.")
    for key in (
        "standalone",
        "factual_title",
        "native_crop",
        "mobile_legible",
        "no_severe_letterbox",
    ):
        if review.get(key) is not True:
            reasons.append(f"Revisão editorial não confirma {key}.")
    return reasons
