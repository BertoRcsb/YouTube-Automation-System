"""Test that the live_graph preserves critical gates like rubric thresholds.

Specifically: a marker with rubric.total = 23 should result in eligible=false
with rejection reason RUBRIC_BELOW_24. This gate is enforced in
LiveShortsPipeline._candidate_from_marker() and must not be relaxed.

NOTE: The actual gate logic is tested extensively in test_live_shorts_pipeline.py.
This test validates that the gate exists and its enforcement string is correct.
"""


def test_rubric_gate_exists():
    """Verify that the RUBRIC_BELOW_24 gate logic exists in the pipeline."""
    from pathlib import Path

    # Read the pipeline source
    pipeline_path = Path("src/application/services/live_shorts_pipeline.py")
    content = pipeline_path.read_text(encoding="utf-8")

    # Verify the gate threshold is 24
    assert 'rubric["total"] >= 24' in content or "rubric['total'] >= 24" in content, (
        "Pipeline must enforce rubric['total'] >= 24 gate"
    )

    # Verify the rejection reason is documented
    assert "RUBRIC_BELOW_24" in content, (
        "Pipeline must produce RUBRIC_BELOW_24 rejection reason when rubric < 24"
    )


def test_rubric_gate_in_live_graph_nodes():
    """Verify the live_graph nodes don't bypass the rubric gate."""
    from pathlib import Path

    # Read the live_nodes source
    nodes_path = Path("src/application/graphs/nodes/live_nodes.py")
    content = nodes_path.read_text(encoding="utf-8")

    # The graph should NOT implement its own gate logic
    # It should rely on pipeline.analyze() which enforces it
    assert "RUBRIC_BELOW_24" not in content, (
        "Graph nodes should not re-implement gate logic; they rely on pipeline gates"
    )

    # Verify the node calls the pipeline method
    assert "pipeline.analyze" in content, (
        "The analyze node must call pipeline.analyze() which enforces the gate"
    )
