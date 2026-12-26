"""Real local graph/store contracts; no provider calls or remote doubles."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
from pathlib import Path

import click
import pytest
from click.testing import CliRunner
from langgraph.checkpoint.memory import InMemorySaver

from src.application.graphs.nodes.vod_nodes import node_ingest, node_prepare_all, node_remote
from src.application.graphs.vod_contract import PrepareOptions
from src.application.graphs.vod_graph import build_prepare_graph, build_publish_graph
from src.application.services.live_shorts_pipeline import (
    LiveShortsPipeline,
    PipelineState,
    _canonical_hash,
)
from src.interfaces.cli.live_graph_commands import _graph_live_status, status_command
from src.interfaces.cli.pipeline_commands import (
    PipelineRunStore,
    _assert_graph_no_blockers,
    _assert_ready_release,
    _build_vod_prepare_state,
    _effective_prepare_privacy,
    _prepare_preflight,
    _run_remote,
    approve_run,
)


@pytest.fixture
def local_storage(tmp_path: Path):
    root = tmp_path / "storage"
    previous = os.environ.get("STORAGE_PATH")
    os.environ["STORAGE_PATH"] = str(root)
    try:
        yield root
    finally:
        if previous is None:
            os.environ.pop("STORAGE_PATH", None)
        else:
            os.environ["STORAGE_PATH"] = previous


def _source(tmp_path: Path) -> Path:
    # Bytes exercise local identity only; no test claims this is valid media.
    source = tmp_path / "source-for-identity.bin"
    source.write_bytes(b"local contract fixture")
    return source


def test_real_graph_preserves_owner_options(tmp_path: Path, local_storage: Path) -> None:
    source = _source(tmp_path)
    thumbnail = tmp_path / "owner-thumbnail.bin"
    thumbnail.write_bytes(b"owner path fixture")
    options = PrepareOptions(
        run_id="owner-options",
        source_path=str(source),
        final_privacy="unlisted",
        optimization_level="MAX",
        game="Gran Turismo 7",
        title="Owner title",
        from_step="SEO",
        skip_vidiq=True,
        thumbnail_path=str(thumbnail),
    )
    saver = InMemorySaver()
    graph = build_prepare_graph(saver).builder.compile(
        checkpointer=saver,
        interrupt_before=["prepare_all"],
    )
    config = {"configurable": {"thread_id": options.run_id}}
    asyncio.run(graph.ainvoke(_build_vod_prepare_state(options), config=config))
    values = graph.get_state(config).values
    for key, value in options.to_state().items():
        assert values[key] == value
    assert PrepareOptions.from_state(values) == options
    assert PipelineRunStore(options.run_id).step_status("INGEST") == "DONE"


def test_old_checkpoint_defaults_private_and_no_vidiq(tmp_path: Path) -> None:
    options = PrepareOptions.from_state(
        {"run_id": "old-checkpoint", "source_path": str(_source(tmp_path))}
    )
    assert options.final_privacy == "private"
    assert options.optimization_level == "MAX"
    assert options.skip_vidiq is True


@pytest.mark.parametrize(
    "invalid", ["", "unknown", "../escape", "/absolute", "a/../../escape", r"x\escape"]
)
def test_invalid_run_id_does_not_create_storage(invalid: str, local_storage: Path) -> None:
    with pytest.raises(click.ClickException, match="run_id"):
        PipelineRunStore(invalid)
    assert not local_storage.exists()


def test_missing_graph_run_id_blocks_without_unknown_store(local_storage: Path) -> None:
    result = asyncio.run(node_ingest({"source_path": "local.bin"}))
    assert result["blockers"]
    assert not local_storage.exists()


def _prepared_for_negative_test(tmp_path: Path, run_id: str):
    source = _source(tmp_path)
    options = PrepareOptions(run_id=run_id, source_path=str(source), final_privacy="private")
    store = PipelineRunStore(run_id)
    assert _prepare_preflight(store, options, source) is False
    # Deliberately incomplete records test rejection/invalidation, not quality PASS.
    store.mark("QUALITY_GATE", "DONE")
    store.mark("READY_FOR_REVIEW", "DONE")
    store.put("publication_manifest_sha256", "old-local-ref")
    return store, options, source


def test_unapproved_local_reopening_clears_review_reference(
    tmp_path: Path, local_storage: Path
) -> None:
    store, options, source = _prepared_for_negative_test(tmp_path, "reopen-local")
    from dataclasses import replace

    assert _prepare_preflight(store, replace(options, from_step="SEO"), source) is False
    assert store.step_status("READY_FOR_REVIEW") == "PENDING"
    assert store.step_status("QUALITY_GATE") == "PENDING"
    assert store.state["approval"] == {"approved": False}
    assert store.get("publication_manifest_sha256") is None


@pytest.mark.parametrize("approved,remote_started", [(True, False), (False, True)])
def test_approved_or_remotely_started_run_never_reopens(
    tmp_path: Path,
    local_storage: Path,
    approved: bool,
    remote_started: bool,
) -> None:
    from dataclasses import replace

    store, options, source = _prepared_for_negative_test(tmp_path, "immutable-run")
    if approved:
        store.state["approval"] = {"approved": True, "manifest_sha256": "old-release"}
        store.save()
    if remote_started:
        store.mark("UPLOAD_PRIVATE", "RUNNING")
    before = store.path.read_bytes()
    with pytest.raises(click.ClickException, match="immutable"):
        _prepare_preflight(store, replace(options, from_step="SEO"), source)
    assert store.path.read_bytes() == before


def test_ready_options_changed_without_reopening_is_rejected(
    tmp_path: Path, local_storage: Path
) -> None:
    from dataclasses import replace

    store, options, source = _prepared_for_negative_test(tmp_path, "changed-options")
    before = store.path.read_bytes()
    with pytest.raises(click.ClickException, match="explicitly reopen"):
        _prepare_preflight(store, replace(options, final_privacy="public"), source)
    assert store.path.read_bytes() == before
    with pytest.raises(click.ClickException, match="preparation steps"):
        _prepare_preflight(store, replace(options, from_step="PUBLISH"), source)


def test_skipped_or_incomplete_review_never_means_ready(local_storage: Path) -> None:
    store = PipelineRunStore("incomplete")
    store.mark("QUALITY_GATE", "SKIPPED")
    store.mark("READY_FOR_REVIEW", "DONE")
    with pytest.raises(click.ClickException, match="must both be DONE"):
        _assert_ready_release(store)
    store.mark("QUALITY_GATE", "DONE")
    with pytest.raises(click.ClickException, match="no passing evidence"):
        _assert_ready_release(store)


def test_real_publish_graph_stops_before_remote(local_storage: Path) -> None:
    graph = build_publish_graph(InMemorySaver())
    run_id = "no-approval"
    result = asyncio.run(
        graph.ainvoke(
            {"run_id": run_id, "blockers": [], "approval_verified": False},
            config={"configurable": {"thread_id": run_id}},
            version="v2",
        )
    ).value
    assert result["approval_verified"] is False
    assert result["blockers"]
    assert all(item["node"] != "remote" for item in result["audit"])
    with pytest.raises(click.ClickException, match="Run not approved"):
        _assert_graph_no_blockers(result)
    direct = asyncio.run(node_remote({"run_id": run_id}))
    assert direct["blockers"]
    forged_local_flag = asyncio.run(node_remote({"run_id": run_id, "approval_verified": True}))
    assert any("Legacy remote" in blocker for blocker in forged_local_flag["blockers"])
    with pytest.raises(RuntimeError, match="Legacy remote"):
        asyncio.run(_run_remote(run_id))


def test_live_status_cannot_infer_ready_from_cwd_empty_or_wrong_file(tmp_path: Path) -> None:
    live_id = "local-live"
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    assert _graph_live_status({}, workspace, live_id) == "BLOCKED"
    assert (
        _graph_live_status(
            {"ready_for_review_path": "", "payload_sha256": "not-proof"}, workspace, live_id
        )
        == "BLOCKED"
    )
    bad = workspace / "ready_for_review.json"
    bad.mkdir()
    assert (
        _graph_live_status(
            {"ready_for_review_path": str(bad), "payload_sha256": "not-proof"}, workspace, live_id
        )
        == "BLOCKED"
    )
    outside = tmp_path / "ready_for_review.json"
    outside.write_text(json.dumps({"live_id": live_id}))
    assert (
        _graph_live_status(
            {"ready_for_review_path": str(outside), "payload_sha256": "not-proof"},
            workspace,
            live_id,
        )
        == "BLOCKED"
    )
    brief = workspace / "recording_brief.json"
    brief.write_text(json.dumps({"live_id": "another-live", "remote_writes_performed": False}))
    assert _graph_live_status({"recording_brief_path": str(brief)}, workspace, live_id) == "BLOCKED"


def test_source_bytes_change_rejected_even_with_explicit_reopening(
    tmp_path: Path, local_storage: Path
) -> None:
    from dataclasses import replace

    store, options, source = _prepared_for_negative_test(tmp_path, "source-mismatch")
    source.write_bytes(b"different bytes")
    before = store.path.read_bytes()
    with pytest.raises(click.ClickException, match="Source identity changed"):
        _prepare_preflight(store, replace(options, from_step="ANALYZE"), source)
    assert store.path.read_bytes() == before


def test_effective_private_quality_decision_survives_local_resume(local_storage: Path) -> None:
    store = PipelineRunStore("quality-private")
    store.state["final_privacy"] = "private"
    store.mark("QUALITY_GATE", "DONE")
    assert _effective_prepare_privacy(store, "public") == "private"
    store.mark("QUALITY_GATE", "PENDING")
    assert _effective_prepare_privacy(store, "public") == "public"


def test_owner_thumbnail_bytes_change_requires_explicit_local_reanalysis(
    tmp_path: Path, local_storage: Path
) -> None:
    import dataclasses

    source = _source(tmp_path)
    thumbnail = tmp_path / "owner-image.bin"
    thumbnail.write_bytes(b"first image input")
    options = PrepareOptions(
        run_id="thumbnail-change", source_path=str(source), thumbnail_path=str(thumbnail)
    )
    store = PipelineRunStore(options.run_id)
    assert not _prepare_preflight(store, options, source)
    thumbnail.write_bytes(b"changed image input")
    before = store.path.read_bytes()
    with pytest.raises(click.ClickException, match="explicitly reopen from ANALYZE"):
        _prepare_preflight(store, dataclasses.replace(options, from_step="SEO"), source)
    assert store.path.read_bytes() == before


@pytest.mark.parametrize("gate", ["SKIPPED", "DONE"])
def test_local_approval_cannot_accept_skipped_or_unproven_quality(
    local_storage: Path, gate: str
) -> None:
    store = PipelineRunStore("approval-review")
    store.mark("QUALITY_GATE", gate)
    store.mark("READY_FOR_REVIEW", "DONE")
    before = store.path.read_bytes()
    result = CliRunner().invoke(approve_run, [store.run_id])
    assert result.exit_code != 0
    assert "QUALITY_GATE" in result.output or "Quality gate" in result.output
    assert store.path.read_bytes() == before
    assert store.state["approval"] == {"approved": False}


def test_real_prepare_node_blocks_changed_checkpoint_source_before_work(
    tmp_path: Path, local_storage: Path
) -> None:
    source = _source(tmp_path)
    store = PipelineRunStore("checkpoint-source-mismatch")
    store.mark("INGEST", "DONE")
    options = PrepareOptions(run_id=store.run_id, source_path=str(source))
    state = _build_vod_prepare_state(options)
    source.write_bytes(b"changed after checkpoint")
    before = store.path.read_bytes()
    result = asyncio.run(node_prepare_all(state))
    assert any("Graph source identity changed" in reason for reason in result["blockers"])
    assert store.path.read_bytes() == before


def test_live_status_requires_matching_persisted_payload(tmp_path: Path) -> None:
    """Exercise status readback with real capture and manifest persistence.

    The READY JSON is an intentional local status fixture; this test verifies
    integrity only and does not claim that media review or publication passed.
    """
    runner = CliRunner()
    with runner.isolated_filesystem(temp_dir=tmp_path):
        source = Path("source.mp4")
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=c=blue:s=1280x720:r=12:d=1",
                "-c:v",
                "libx264",
                "-threads",
                "2",
                "-pix_fmt",
                "yuv420p",
                str(source),
            ],
            check=True,
            timeout=60,
        )
        live_id = "status-integrity"
        pipeline = LiveShortsPipeline(live_id)
        workspace = pipeline.workspace
        capture = pipeline.capture(source)
        write = pipeline._write_json
        research = {"sources": []}
        approved = [{"candidate_id": "status-fixture"}]
        payload = {
            "source_sha256": capture["sha256"],
            "research": research,
            "approved": approved,
            "music_license_manifest": {},
        }
        report = {
            "live_id": live_id,
            "status": "READY_FOR_REVIEW",
            "approved_count": len(approved),
            "approved_candidates": approved,
            "gates": {"status_fixture": True},
            "source_sha256": capture["sha256"],
            "payload_sha256": "not-a-digest",
            "remote_writes_performed": False,
            "publication_authorized": False,
        }
        for name, doc in (
            ("candidates.json", {"candidates": []}),
            ("research_evidence.json", research),
            ("review_decisions.json", {"reviews": []}),
            ("approved_metadata.json", {"metadata": []}),
            ("render_qc.json", {"render_qc": []}),
        ):
            write(workspace / name, doc)
        for state in (
            PipelineState.ANALYZED,
            PipelineState.REVIEW_REQUIRED,
            PipelineState.READY_FOR_REVIEW,
        ):
            pipeline._transition(state)
        ready_path = workspace / "ready_for_review.json"
        write(ready_path, report)

        def status() -> str:
            response = runner.invoke(status_command, [live_id])
            assert response.exit_code == 0, response.output
            return json.loads(response.output)["status"]

        # A nonempty arbitrary hash was previously sufficient even without
        # contemporaneous evidence. Retain a real manifest, then check both
        # stale manifest bytes and recomputation of the canonical payload.
        assert status() == "BLOCKED"
        pipeline._refresh_evidence_manifest()
        assert status() == "BLOCKED"
        report["payload_sha256"] = _canonical_hash(payload)
        write(ready_path, report)
        assert status() == "BLOCKED"
        pipeline._refresh_evidence_manifest()
        assert status() == "READY_FOR_REVIEW"
        assert (
            _graph_live_status(
                {
                    "ready_for_review_path": str(ready_path),
                    "source_sha256": capture["sha256"],
                    "payload_sha256": report["payload_sha256"],
                },
                workspace,
                live_id,
            )
            == "READY_FOR_REVIEW"
        )
        report["payload_sha256"] = "0" * 64
        write(ready_path, report)
        pipeline._refresh_evidence_manifest()
        assert status() == "BLOCKED"
        assert report["publication_authorized"] is False
