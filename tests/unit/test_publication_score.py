"""Publication quality score: composite math, strict missing gates, env threshold, remote gate."""

from types import SimpleNamespace

import pytest

from src.application.services.publication_score import (
    PUBLICATION_SCORE_THRESHOLD,
    WEIGHTS,
    compute_publication_score,
    publication_score_threshold,
)


def test_weights_sum_to_one():
    assert abs(sum(WEIGHTS.values()) - 1.0) < 1e-9


def test_composite_math_and_breakdown():
    result = compute_publication_score(
        engagement_score=0.8,  # -> 80
        identity_confidence=0.9,  # -> 90
        title_score=70.0,
        thumbnail_score=60.0,
    )
    expected = 80 * 0.35 + 70 * 0.30 + 60 * 0.20 + 90 * 0.15
    assert result["score"] == pytest.approx(expected, abs=0.01)
    assert result["threshold"] == PUBLICATION_SCORE_THRESHOLD
    assert result["passes"] is (result["score"] >= result["threshold"])
    breakdown = result["breakdown"]
    assert breakdown["engagement"] == {
        "score": 80.0,
        "status": "MEASURED",
        "weight": 0.35,
        "weighted": 28.0,
    }
    assert breakdown["title"]["score"] == 70.0
    assert breakdown["thumbnail"]["score"] == 60.0
    assert breakdown["identity"]["score"] == 90.0
    # weakest components are the two lowest scores
    assert result["weakest_components"] == ["thumbnail", "title"]


def test_missing_components_block_max_and_are_reported():
    result = compute_publication_score()
    assert result["score"] == 0
    assert result["passes"] is False
    for item in result["breakdown"].values():
        assert item["status"] == "MISSING_BLOCKING"
        assert item["score"] is None


def test_partial_signals_do_not_crash():
    result = compute_publication_score(engagement_score=0.2)
    assert result["breakdown"]["engagement"]["status"] == "MEASURED"
    assert result["breakdown"]["title"]["status"] == "MISSING_BLOCKING"
    expected = 20 * 0.35
    assert result["score"] == pytest.approx(expected, abs=0.01)


def test_scores_clamped_to_0_100():
    result = compute_publication_score(
        engagement_score=5.0, identity_confidence=-1.0, title_score=150.0, thumbnail_score=-3.0
    )
    assert result["breakdown"]["engagement"]["score"] == 100.0
    assert result["breakdown"]["identity"]["score"] == 0.0
    assert result["breakdown"]["title"]["score"] == 100.0
    assert result["breakdown"]["thumbnail"]["score"] == 0.0


def test_env_threshold_override(monkeypatch):
    monkeypatch.setenv("PUBLICATION_SCORE_THRESHOLD", "85")
    assert publication_score_threshold() == 85
    result = compute_publication_score(
        engagement_score=0.8, identity_confidence=0.9, title_score=80.0, thumbnail_score=80.0
    )
    assert result["threshold"] == 85
    assert result["passes"] is False
    monkeypatch.setenv("PUBLICATION_SCORE_THRESHOLD", "not-a-number")
    assert publication_score_threshold() == PUBLICATION_SCORE_THRESHOLD
    monkeypatch.delenv("PUBLICATION_SCORE_THRESHOLD")
    assert publication_score_threshold() == PUBLICATION_SCORE_THRESHOLD


# ---------------------------------------------------------------------------
# Remote-stage gate: below threshold blocks public, above allows it
# ---------------------------------------------------------------------------


def _remote_gate_run(tmp_path, monkeypatch, run_id: str, publication_score: float):
    from click.testing import CliRunner

    from src.interfaces.cli import main as cli_main
    from src.interfaces.cli import pipeline_commands
    from src.interfaces.cli.pipeline_commands import PipelineRunStore
    from tests.fakes.legacy_youtube import FakeYouTubeClient, make_synthetic_video

    fake_client = FakeYouTubeClient(credentials=SimpleNamespace(token="fake-token"))

    async def _fake_authenticated_service(self):
        return SimpleNamespace(token="fake-token")

    monkeypatch.setenv("STORAGE_PATH", str(tmp_path / "storage"))
    monkeypatch.setattr(cli_main, "_has_write_scope", lambda _credentials: True)
    monkeypatch.setattr(
        "src.infrastructure.youtube.youtube_oauth.YouTubeOAuthClient.get_authenticated_service",
        _fake_authenticated_service,
    )
    monkeypatch.setattr(
        "src.infrastructure.youtube.youtube_client.YouTubeClient", lambda credentials: fake_client
    )
    monkeypatch.setattr(pipeline_commands, "PROCESSING_POLL_INTERVAL_SECONDS", 0)

    source_path = make_synthetic_video(tmp_path)
    store = PipelineRunStore(run_id)
    store.state.update({"input": str(source_path), "final_privacy": "public"})
    rendered = tmp_path / "rendered.mp4"
    rendered.write_bytes(source_path.read_bytes())
    thumb = tmp_path / "thumb.jpg"
    thumb.write_bytes(b"\xff\xd8fakejpeg")
    store.put("rendered_file", str(rendered))
    store.put("final_title", "Gate Test Title")
    store.put("final_description", "desc")
    store.put("final_tags", ["tag"])
    store.put("thumbnail_winner", str(thumb))
    store.put("publication_score", publication_score)
    store.put(
        "publication_score_breakdown",
        {
            "score": publication_score,
            "threshold": 90,
            "passes": publication_score >= 90,
            "breakdown": {},
            "weakest_components": ["engagement", "title"],
        },
    )
    release, artifacts, release_path = pipeline_commands._release_artifacts(store)
    store.put("release_id", release.release_id)
    store.put("spec_hash", release.spec_hash)
    store.put("release_manifest_path", str(release_path))
    store.put("release_artifacts", artifacts)
    store.mark("READY_FOR_REVIEW", "DONE")
    manifest = pipeline_commands._publication_manifest(store)
    store.put("publication_manifest", manifest)
    store.put("publication_manifest_sha256", pipeline_commands._manifest_sha256(manifest))
    store.state["approval"] = {
        "approved": True,
        "manifest_sha256": pipeline_commands._manifest_sha256(manifest),
        "release_id": release.release_id,
    }
    store.save()

    result = CliRunner().invoke(pipeline_commands.resume_run, [run_id])
    return fake_client, result, PipelineRunStore(run_id)


def _assert_remote_legacy_blocked(fake_client, result, store) -> None:
    """Contrato atual: `resume-run` sem OwnerOrder é bloqueado antes de qualquer
    chamada ao canal. Nenhum evento remoto, nenhum SCORE_GATE, nenhum PUBLISH."""
    assert result.exit_code != 0, result.output
    assert "Remote publication requires --order-id" in result.output
    assert fake_client.events == []
    assert not store.done("SCORE_GATE")
    assert not store.done("PUBLISH")


def test_remote_gate_blocks_public_below_threshold(tmp_path, monkeypatch):
    """Score abaixo do limiar: o público não sai. Hoje o bloqueio legado vem antes
    do SCORE_GATE, então nada é escrito, nem a visibilidade muda."""
    fake_client, result, store = _remote_gate_run(tmp_path, monkeypatch, "score-gate-low", 42.0)
    _assert_remote_legacy_blocked(fake_client, result, store)


def test_remote_gate_allows_public_at_or_above_threshold(tmp_path, monkeypatch):
    """Score acima do limiar: o score não é atalho. O comando legado segue bloqueado
    e nada é publicado, mesmo com score 95."""
    fake_client, result, store = _remote_gate_run(tmp_path, monkeypatch, "score-gate-high", 95.0)
    _assert_remote_legacy_blocked(fake_client, result, store)


def test_remote_gate_respects_env_threshold(tmp_path, monkeypatch):
    """Limiar via env (90) com score 88: bloqueado pelo legado, sem escrita no canal."""
    monkeypatch.setenv("PUBLICATION_SCORE_THRESHOLD", "90")
    fake_client, result, store = _remote_gate_run(tmp_path, monkeypatch, "score-gate-env", 88.0)
    _assert_remote_legacy_blocked(fake_client, result, store)
