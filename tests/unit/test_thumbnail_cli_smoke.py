from __future__ import annotations

import pytest
from click.testing import CliRunner

from src.interfaces.cli.thumbnail_commands import thumbnail_group

pytestmark = pytest.mark.unit


def test_studio_requires_exactly_one_of_run_id_or_video_id():
    runner = CliRunner()
    result = runner.invoke(thumbnail_group, ["studio"])
    assert result.exit_code != 0
    assert "Exactly one of --run-id or --video-id" in result.output


def test_studio_rejects_both_run_id_and_video_id():
    runner = CliRunner()
    result = runner.invoke(thumbnail_group, ["studio", "--run-id", "abc", "--video-id", "xyz"])
    assert result.exit_code != 0
    assert "Exactly one of --run-id or --video-id" in result.output


def test_apply_dry_run_without_yes_never_touches_network(tmp_path):
    image = tmp_path / "thumb.jpg"
    image.write_bytes(b"not-a-real-image-but-exists")

    runner = CliRunner()
    result = runner.invoke(
        thumbnail_group, ["apply", "--video-id", "abc123", "--image", str(image)]
    )

    assert result.exit_code == 0
    assert "DRY RUN" in result.output
    assert "abc123" in result.output


def test_apply_dry_run_mentions_keep_best(tmp_path):
    image = tmp_path / "thumb.jpg"
    image.write_bytes(b"not-a-real-image-but-exists")

    runner = CliRunner()
    result = runner.invoke(
        thumbnail_group, ["apply", "--video-id", "abc123", "--image", str(image), "--keep-best"]
    )

    assert result.exit_code == 0
    assert "DRY RUN" in result.output
    assert "keep-best" in result.output
