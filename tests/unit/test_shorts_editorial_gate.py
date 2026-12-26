from __future__ import annotations

import pytest

from src.application.services.daily_publication import DailyPublication
from src.application.services.shorts_editorial_gate import short_review_reasons


def _package():
    return {
        "kind": "shorts",
        "channel_id": "channel",
        "session_id": "session",
        "candidate_id": "candidate",
        "video_sha256": "a" * 64,
        "source_sha256": "b" * 64,
        "title": "Interação da equipe",
        "description": "Conversa completa",
        "report": {
            "status": "READY_FOR_REVIEW",
            "quality": {
                "passed": True,
                "source_resolution": [3840, 2160],
                "upscaled": False,
                "layout_mode": "native_crop",
                "gameplay_rect": {"x": 0, "y": 0, "width": 1080, "height": 1920},
                "ffprobe": {
                    "width": 1080,
                    "height": 1920,
                    "duration_seconds": 17,
                    "has_audio": True,
                },
            },
        },
    }


def _verified(package):
    package["report"]["short_editorial_review"] = {
        "status": "VERIFIED",
        **{
            key: package[key]
            for key in (
                "channel_id",
                "session_id",
                "candidate_id",
                "video_sha256",
                "source_sha256",
                "title",
                "description",
            )
        },
        "opening_evidence": "Pergunta",
        "context_evidence": "Resposta da equipe",
        "payoff_evidence": "Conclusão",
        **dict.fromkeys(
            ("standalone", "factual_title", "native_crop", "mobile_legible", "no_severe_letterbox"),
            True,
        ),
    }
    return package


@pytest.mark.parametrize(
    "observed",
    [
        "menu",
        "running",
        "briefing_cut",
        "false_title",
        "reaction_to_past",
        "past_event_chat",
        "combat_without_payoff",
        "late_action",
        "wait_then_action",
        "humor_needs_reedit",
        "benchmark",
    ],
)
def test_activity_only_never_authorizes(observed):
    package = _package()
    package["report"]["evidence"] = {"activity_windows": [observed]}
    assert short_review_reasons(package)
    with pytest.raises(ValueError, match="REVIEW_REQUIRED"):
        DailyPublication._validate_media(package)


@pytest.mark.parametrize("source", [[1920, 1080], [1280, 720], [1080, 1800]])
def test_native_crop_resolution(source):
    package = _verified(_package())
    package["report"]["quality"]["source_resolution"] = source
    assert short_review_reasons(package)


@pytest.mark.parametrize(
    "key", ["standalone", "factual_title", "native_crop", "mobile_legible", "no_severe_letterbox"]
)
def test_review_must_confirm_each_check(key):
    package = _verified(_package())
    package["report"]["short_editorial_review"][key] = False
    assert short_review_reasons(package)


def test_reviewed_conversation_requires_trusted_review_integration_not_combat():
    package = _verified(_package())
    reasons = short_review_reasons(package)
    assert len(reasons) == 1
    assert "Fluxo confiável" in reasons[0]
    with pytest.raises(ValueError, match="REVIEW_REQUIRED"):
        DailyPublication._validate_media(package)


def test_false_attestation_with_honest_graphic_still_blocked():
    package = _verified(_package())
    quality = package["report"]["quality"]
    quality["layout_mode"] = "honest_graphic"
    quality["gameplay_rect"] = {"x": 0, "y": 656, "width": 1080, "height": 607}
    reasons = short_review_reasons(package)
    assert any("letterbox severo" in reason for reason in reasons)
    with pytest.raises(ValueError, match="REVIEW_REQUIRED"):
        DailyPublication._validate_media(package)


def test_missing_geometry_and_identity_blocked():
    package = _verified(_package())
    package["report"]["quality"].pop("gameplay_rect")
    package.pop("channel_id")
    reasons = short_review_reasons(package)
    assert any("letterbox severo" in reason for reason in reasons)
    assert any("versão exata" in reason for reason in reasons)


def test_title_or_render_change_invalidates_review():
    package = _verified(_package())
    package["title"] = "Resultado inventado"
    assert short_review_reasons(package)
    package = _verified(_package())
    package["video_sha256"] = "c" * 64
    assert short_review_reasons(package)


def test_missing_payoff_or_upscale_blocks():
    package = _verified(_package())
    package["report"]["short_editorial_review"]["payoff_evidence"] = ""
    assert short_review_reasons(package)
    package = _verified(_package())
    package["report"]["quality"]["upscaled"] = True
    assert short_review_reasons(package)


@pytest.mark.asyncio
async def test_legacy_bridge_blocks_new_short_before_oauth(tmp_path, monkeypatch):
    from argparse import Namespace

    from scripts import upload_approved_live_short as bridge

    report_path = tmp_path / "ready.json"
    approval_path = tmp_path / "approval.json"
    media = tmp_path / "short.mp4"
    media.write_bytes(b"old approved bytes")
    digest = bridge._sha256(media)
    import json

    report_path.write_text(
        json.dumps(
            {
                "status": "READY_FOR_REVIEW",
                "payload_sha256": "legacy",
                "approved_candidates": [
                    {
                        "candidate_id": "old",
                        "metadata": {},
                        "render_qc": {
                            "passed": True,
                            "upscaled": False,
                            "width": 1080,
                            "height": 1920,
                            "fps": 60,
                            "has_audio": True,
                            "output_path": str(media),
                            "render_sha256": digest,
                            "verified_render_sha256": digest,
                        },
                    }
                ],
            }
        )
    )
    approval_path.write_text(json.dumps({"approved": True, "payload_sha256": "legacy"}))

    def forbidden():
        pytest.fail("OAuth must not be accessed for a blocked Short")

    monkeypatch.setattr(bridge, "get_secret_provider", forbidden)
    args = Namespace(
        report=str(report_path),
        approval=str(approval_path),
        candidate_id=None,
        privacy_status="private",
    )
    with pytest.raises(ValueError, match="REVIEW_REQUIRED"):
        await bridge._run(args)
