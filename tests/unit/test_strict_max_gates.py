from pathlib import Path

from src.application.workflow.quality import audit_transcript, validate_timeline
from src.application.workflow.release import ReleaseBuilder
from src.interfaces.cli.main import InvalidReleaseBindingError, _load_approved_release


def test_repetitive_out_of_range_transcript_is_invalid():
    segments = [
        {"start": index, "end": index + 1, "text": "tô pedindo repagodra"}
        for index in range(20)
    ]
    segments[-1]["end"] = 1800
    audit = audit_transcript(
        {"segments": segments},
        duration_ms=1_751_700,
    )
    assert audit.status == "INVALID"
    assert "TRANSCRIPT_REPETITIVE" in audit.reasons
    assert "TRANSCRIPT_LOW_LEXICAL_DIVERSITY" in audit.reasons
    assert "TRANSCRIPT_TIMESTAMP_OUT_OF_RANGE" in audit.reasons


def test_long_segment_and_dominant_token_hallucination_is_invalid():
    segments = [
        {"start": 0, "end": 10, "text": "avanço tático pela estrada"},
        {"start": 10, "end": 180, "text": "tanque " * 120},
    ]
    audit = audit_transcript({"segments": segments}, duration_ms=200_000)
    assert audit.status == "INVALID"
    assert "TRANSCRIPT_SEGMENT_DURATION_OUTLIER" in audit.reasons
    assert "TRANSCRIPT_TOKEN_DOMINANCE" in audit.reasons


def test_timeline_must_be_ordered_and_cover_source():
    passed, reasons = validate_timeline(
        {"mappings": [{"start_ms": 100, "end_ms": 200}, {"start_ms": 0, "end_ms": 50}]},
        duration_ms=1_000,
    )
    assert not passed
    assert "TIMELINE_NOT_ORDERED" in reasons
    assert "TIMELINE_COVERAGE_INCOMPLETE" in reasons


def test_release_hashes_file_bytes(tmp_path: Path):
    video = tmp_path / "video.bin"
    video.write_bytes(b"first")
    artifacts = {name: video for name in ("video", "metadata", "thumbnail", "timeline", "evidence")}
    builder = ReleaseBuilder("spec")
    release = builder.build("release", artifacts)
    video.write_bytes(b"changed")
    assert not builder.verify(release, artifacts)


def test_simulation_release_cannot_authorize_remote_write(tmp_path: Path):
    files = {}
    for name in ("video", "metadata", "thumbnail", "timeline", "evidence"):
        path = tmp_path / name
        path.write_text(name)
        files[name] = str(path)
    release = ReleaseBuilder("spec").build("simulation-release", files)
    manifest = tmp_path / "release.json"
    manifest.write_text(release.model_dump_json())
    approval = {
        "run_id": "run-1",
        "release_id": release.release_id,
        "spec_hash": release.spec_hash,
        "release_manifest_path": str(manifest),
        "release_artifacts": files,
    }
    try:
        _load_approved_release("run-1", approval)
    except InvalidReleaseBindingError as exc:
        assert "simulation" in str(exc)
    else:
        raise AssertionError("simulation release was accepted for remote write")
