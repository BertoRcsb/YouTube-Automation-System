"""Regression test for ERR-WS09-002.

An independent audit found that YouTubeMasterOrchestrator.publish() built a
PublicationResult(status="PUBLISHED") and flipped the run to
WorkflowState.PUBLISHED without ever calling the YouTube API (no
YouTubeClient / youtube_gateway / upload_video usage anywhere in that
module), and this was reachable via the CLI `publish` command and
`make publish`.

This test asserts the fake path has been removed (not merely papered over)
and that the CLI `publish` command now always drives the real,
API-calling, verified publish flow.
"""

import inspect

import pytest

from src.application.orchestrators import master_orchestrator
from src.interfaces.cli import main as cli_main
from src.interfaces.cli import workflow_commands


@pytest.mark.unit
class TestNoFakePublishPath:
    def test_orchestrator_has_no_publish_method(self):
        """YouTubeMasterOrchestrator must not expose a fabricating publish()."""
        assert not hasattr(master_orchestrator.YouTubeMasterOrchestrator, "publish"), (
            "YouTubeMasterOrchestrator.publish() was removed because it set "
            "status=PUBLISHED without calling any YouTube API. Do not "
            "reintroduce it unless wired to a real YouTubeClient call and "
            "real remote verification."
        )

    def test_orchestrator_module_has_no_youtube_publication_fabrication(self):
        """The orchestrator module must not fabricate PublicationResult(status=PUBLISHED)."""
        source = inspect.getsource(master_orchestrator)
        assert 'status="PUBLISHED"' not in source, (
            "master_orchestrator.py must not construct a PublicationResult "
            "with status=PUBLISHED; that status may only be set after a "
            "real YouTube API call has been made and verified."
        )

    def test_workflow_commands_has_no_publish_function(self):
        """workflow_commands must not expose the fake DB-workflow publish() helper."""
        assert not hasattr(workflow_commands, "publish"), (
            "workflow_commands.publish() delegated to the fabricating "
            "orchestrator.publish() and was removed."
        )

    def test_cli_publish_command_uses_real_publish_path_only(self):
        """The `publish` CLI command must call the real, verified publish flow.

        It must not call workflow_commands.publish (removed) and must call
        _publish_approved_metadata, which performs a genuine YouTubeClient
        videos.update call and verifies the remote state afterwards.
        """
        source = inspect.getsource(cli_main.publish.callback)
        assert "workflow_commands.publish" not in source, (
            "CLI `publish` command must not call the removed fake "
            "workflow_commands.publish() fallback."
        )
        assert "_publish_approved_metadata" in source, (
            "CLI `publish` command must drive the real "
            "_publish_approved_metadata flow (real YouTubeClient API call + "
            "remote verification)."
        )

    def test_publish_approved_metadata_calls_real_youtube_client(self):
        """The real publish path must actually touch YouTubeClient."""
        source = inspect.getsource(cli_main._publish_approved_metadata)
        assert "YouTubeClient(" in source
        assert "update_video_metadata" in source
        assert "get_video_details" in source
