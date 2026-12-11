from pathlib import Path


ROOT = Path(__file__).parents[2]
CANONICAL = ROOT / "src" / "application"


def test_canonical_agents_have_no_niche_defaults():
    source = (CANONICAL / "agents" / "master_agents.py").read_text()
    lowered = source.lower()
    assert " or \"gaming\"" not in lowered
    assert "ps5" not in lowered
    assert "real gameplay" not in lowered


def test_dry_run_simulation_does_not_import_legacy_pipeline_commands():
    source = (CANONICAL / "workflow" / "simulation.py").read_text()
    assert "pipeline_commands" not in source
    assert "youtube_client" not in source.lower()
    assert "upload_video" not in source.lower()
