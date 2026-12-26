"""Test that the live_graph module has no remote API imports.

REQUIREMENT: The graph must NOT import YouTubeClient or googleapiclient.
Upload and scheduling remain external, behind explicit human approval.
"""

import sys
from pathlib import Path


def test_live_graph_no_googleapiclient_imports():
    """Verify that live_graph.py doesn't import googleapiclient."""
    graph_path = Path("src/application/graphs/live_graph.py")
    content = graph_path.read_text(encoding="utf-8")

    # Check for actual imports, not just mentions in comments/docstrings
    assert "from googleapiclient" not in content, (
        "live_graph.py must not import from googleapiclient"
    )
    assert "import googleapiclient" not in content, "live_graph.py must not import googleapiclient"
    assert "from src.infrastructure.youtube.youtube_client import YouTubeClient" not in content, (
        "live_graph.py must not import YouTubeClient"
    )


def test_live_nodes_no_googleapiclient_imports():
    """Verify that live_nodes.py doesn't import googleapiclient."""
    nodes_path = Path("src/application/graphs/nodes/live_nodes.py")
    content = nodes_path.read_text(encoding="utf-8")

    # Check for actual imports, not just mentions
    assert "from googleapiclient" not in content, (
        "live_nodes.py must not import from googleapiclient"
    )
    assert "import googleapiclient" not in content, "live_nodes.py must not import googleapiclient"
    assert "from src.infrastructure.youtube.youtube_client import YouTubeClient" not in content, (
        "live_nodes.py must not import YouTubeClient"
    )


def test_live_graph_module_no_remote_imports():
    """Verify that importing the graph module doesn't pull in remote APIs."""
    # Remove live_graph from sys.modules if it was already imported
    modules_to_remove = [key for key in sys.modules if key.startswith("src.application.graphs")]
    for mod in modules_to_remove:
        del sys.modules[mod]

    # Import the module
    from src.application.graphs import live_graph as lg_module

    # Check that the module doesn't have these attributes
    assert not hasattr(lg_module, "YouTubeClient"), "live_graph must not reference YouTubeClient"
    assert not hasattr(lg_module, "googleapiclient"), (
        "live_graph must not reference googleapiclient"
    )

    # Verify build_live_graph is callable
    assert callable(lg_module.build_live_graph), "live_graph.build_live_graph must be callable"
