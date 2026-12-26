"""Real local data-boundary tests; no credentials or external publication."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.application.services.daily_epic_prompt import (
    _cap,
    _climas_of,
    _read_universe_file,
    scene_from_title,
)
from src.application.services.knowledge_base import KnowledgeBase, _load_yaml
from src.application.services.learning.ledger_store import ledger_path, load_ledger, save_ledger
from src.application.services.learning.ledgers import LEDGER_NAMES
from src.application.services.publication_schedule import load_schedule
from src.application.services.series_templates import SeriesTemplates
from src.application.services.short_batch import ShortBatchError, verify_approval
from src.application.workflow.local_store import LocalRunStore

pytestmark = pytest.mark.integration


def test_run_and_approval_files_require_objects(tmp_path: Path) -> None:
    store = LocalRunStore(tmp_path)
    run_path = store.save("run", {"status": "READY_FOR_REVIEW", "release_id": "local-fixture"})
    assert store.load("run")["release_id"] == "local-fixture"
    assert store.approval("run") is None
    approval_path = store.approve("run", approved_by="isolated fixture")
    assert store.approval("run")["status"] == "APPROVED"
    approval_path.write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError, match="approval must contain a JSON object"):
        store.approval("run")
    run_path.write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError, match="run must contain a JSON object"):
        store.load("run")


def test_ledger_missing_and_invalid_have_distinct_outcomes(tmp_path: Path) -> None:
    name = sorted(LEDGER_NAMES)[0]
    assert load_ledger(name, base_dir=tmp_path) == {}
    path = save_ledger(name, {"key": {"metric": 1}}, base_dir=tmp_path)
    assert path == ledger_path(name, base_dir=tmp_path)
    assert load_ledger(name, base_dir=tmp_path) == {"key": {"metric": 1}}
    path.write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError, match="ledger must contain a JSON object"):
        load_ledger(name, base_dir=tmp_path)


def test_required_schedule_and_optional_knowledge_yaml(tmp_path: Path) -> None:
    path = tmp_path / "data.yaml"
    path.write_text("timezone: America/Sao_Paulo\n", encoding="utf-8")
    assert load_schedule(path) == {"timezone": "America/Sao_Paulo"}
    path.write_text("- not a mapping\n", encoding="utf-8")
    with pytest.raises(ValueError, match="schedule must contain a YAML mapping"):
        load_schedule(path)
    assert _load_yaml(path) == {}
    assert KnowledgeBase(platforms={"valid": {"width": 1080}, "invalid": []}).platform_spec(
        "valid"
    ) == {"width": 1080}
    assert KnowledgeBase(platforms={"invalid": []}).platform_spec("invalid") == {}
    assert KnowledgeBase().platform_spec("missing") == {}


def test_batch_approval_malformed_or_mismatched_fails_closed(tmp_path: Path) -> None:
    manifest = tmp_path / "manifest.json"
    manifest.write_text("{}", encoding="utf-8")
    approval = manifest.with_suffix(".approval.json")
    with pytest.raises(ShortBatchError, match="no human approval"):
        verify_approval(manifest)
    approval.write_text("[]", encoding="utf-8")
    with pytest.raises(ShortBatchError, match="approval must contain a JSON object"):
        verify_approval(manifest)
    approval.write_text(json.dumps({"manifest_sha256": "wrong"}), encoding="utf-8")
    with pytest.raises(ShortBatchError, match="approved manifest changed"):
        verify_approval(manifest)


def test_series_templates_render_only_textual_patterns(tmp_path: Path) -> None:
    template_file = tmp_path / "series.yaml"
    template_file.write_text(
        "games:\n  sample:\n    aliases: [Sample]\n    display_name: Sample\n"
        '    title_patterns: ["{game}: {hook}"]\n',
        encoding="utf-8",
    )
    templates = SeriesTemplates.load(template_file)
    entry = templates.match("Sample")
    assert entry is not None
    assert templates.render_title(entry, hook="Ação") == "Sample: Ação"
    with pytest.raises(ValueError, match="textual title pattern"):
        templates.render_title({"title_patterns": [42]}, hook="Ação")
    assert templates.render_title({}, hook="Ação").endswith("Ação")


def test_epic_prompt_reads_real_universe_mapping() -> None:
    universe = _read_universe_file()
    entries = universe["cenas_titulo"]
    first = entries[0]
    title = first["palavras"][0]
    assert scene_from_title(title, "Arma Reforger") == first["cena"].strip()
    assert _climas_of("Arma Reforger") == universe["climas"]
    assert _cap("  ação") == "Ação"
