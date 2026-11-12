import json

import pytest
from click.testing import CliRunner

from src.application.services.optimization_flow import (
    assert_approved_manifest_unchanged,
    changeset_approval_manifest_sha256,
)
from src.interfaces.cli.main import _load_approved_changeset_for_publish, cli


def _changeset(video_id: str, changeset_id: str) -> dict:
    return {
        "changeset_id": changeset_id,
        "video_id": video_id,
        "state": "READY_FOR_REVIEW",
        "before": {
            "title": "Antes",
            "description": "Descrição anterior",
            "tags": ["anterior"],
            "checksum_sha256": "a" * 64,
        },
        "after": {
            "title": "Depois",
            "description": "Descrição aprovada",
            "tags": ["aprovada"],
            "thumbnail_path": "/tmp/thumb.jpg",
            "thumbnail_sha256": "b" * 64,
        },
        "preserved": {
            "categoryId": "20",
            "privacyStatus": "public",
            "publishedAt": "2026-11-12T02:09:32Z",
        },
        "kind": "live",
    }


def test_exact_changeset_approval_skips_db_and_binds_manifest(tmp_path, monkeypatch) -> None:
    video_id = "qlMsP-kC3ZY"
    changeset_id = f"{video_id}-{'a' * 12}"
    changeset_dir = tmp_path / "storage" / "changesets"
    changeset_dir.mkdir(parents=True)
    path = changeset_dir / f"{video_id}_changeset.json"
    path.write_text(json.dumps(_changeset(video_id, changeset_id)))
    monkeypatch.chdir(tmp_path)

    async def db_approval_must_not_run(*_args, **_kwargs):
        raise AssertionError("exact local approval must not approve a DB workflow")

    monkeypatch.setattr(
        "src.interfaces.cli.workflow_commands.approve",
        db_approval_must_not_run,
    )

    result = CliRunner().invoke(
        cli,
        [
            "approve",
            video_id,
            "--changeset-id",
            changeset_id,
            "--approved-by",
            "Ronan",
        ],
    )

    assert result.exit_code == 0, result.output
    approved = json.loads(path.read_text())
    assert approved["state"] == "APPROVED"
    assert approved["approved_by"] == "Ronan"
    assert approved["approval_manifest_sha256"] == changeset_approval_manifest_sha256(approved)
    assert "Status: APPROVED" in result.output


def test_approved_manifest_rejects_post_approval_mutation() -> None:
    changeset = _changeset("qlMsP-kC3ZY", "qlMsP-kC3ZY-aaaaaaaaaaaa")
    changeset["state"] = "APPROVED"
    changeset["approval_manifest_sha256"] = changeset_approval_manifest_sha256(changeset)

    assert_approved_manifest_unchanged(changeset)
    changeset["after"]["title"] = "Alterado depois da aprovação"

    with pytest.raises(ValueError, match="manifest changed"):
        assert_approved_manifest_unchanged(changeset)


def test_publish_loader_selects_the_exact_approved_changeset(tmp_path, monkeypatch) -> None:
    video_id = "qlMsP-kC3ZY"
    exact_id = f"{video_id}-{'a' * 12}"
    other_id = f"{video_id}-{'b' * 12}"
    changeset_dir = tmp_path / "storage" / "changesets"
    changeset_dir.mkdir(parents=True)

    exact = _changeset(video_id, exact_id)
    exact["state"] = "APPROVED"
    other = _changeset(video_id, other_id)
    other["state"] = "APPROVED"
    exact_path = changeset_dir / f"{video_id}_approved_exact.json"
    exact_path.write_text(json.dumps(exact))
    (changeset_dir / f"{video_id}_approved_other.json").write_text(json.dumps(other))
    monkeypatch.chdir(tmp_path)

    selected_path, selected = _load_approved_changeset_for_publish(video_id, exact_id)

    assert selected_path.resolve() == exact_path.resolve()
    assert selected["changeset_id"] == exact_id
    assert selected["changeset_id"] != other_id
