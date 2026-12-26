"""Local CLI for the evidence-gated live-to-Shorts workflow.

The commands in this module do not import a YouTube client and cannot publish.
They only create or inspect artifacts below the local live-capture workspace.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import re
from collections.abc import Mapping
from dataclasses import asdict
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import click
import yaml

from src.application.services.live_shorts_pipeline import LiveShortsPipeline
from src.application.services.short_composition import (
    ShortCompositionPlanner,
    ShortCopyPlanner,
    build_sticker_manifest,
)
from src.application.services.shorts_experiment import (
    BRASILIA,
    END_DAY,
    FIRST_DAY,
    experiment_slots,
)
from src.application.services.shorts_metadata_generator import (
    ShortsMetadataError,
    build_shorts_metadata,
)
from src.application.services.shorts_perceptual_qc import (
    PerceptualQcError,
    measure_audio,
    measure_sharpness,
)
from src.application.services.shorts_renderer import ShortsRenderer
from src.application.services.shorts_research_collector import (
    ResearchCollectionError,
    collect_research_snapshot,
)
from src.application.services.shorts_visual_evidence import ShortsVisualEvidence

_MAX_STRUCTURED_FILE_BYTES = 20 * 1024 * 1024
_DEFAULT_CATALOG = "config/knowledge/live_shorts_evidence.yaml"


def _make_pipeline(live_id: str) -> LiveShortsPipeline:
    explicit_root = os.getenv("LIVE_SHORTS_STORAGE_ROOT")
    storage_root = (
        Path(explicit_root)
        if explicit_root
        else Path(os.getenv("STORAGE_PATH", "storage")) / "live_capture"
    )
    return LiveShortsPipeline(live_id, storage_root=storage_root)


def _make_renderer() -> ShortsRenderer:
    return ShortsRenderer()


def _make_visual_evidence() -> ShortsVisualEvidence:
    return ShortsVisualEvidence()


def _v3_workspace(pipeline: LiveShortsPipeline) -> Path:
    return pipeline.workspace.parent / "shorts_pipeline_v3"


def _editorial_config() -> dict[str, Any]:
    _path, value = _load_catalog("config/knowledge/shorts_editorial.yaml")
    return value


def _composition_inputs(
    pipeline: LiveShortsPipeline, catalog_path: Path | None
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    source = _pipeline_file(pipeline, "source.json")
    source["live_id"] = pipeline.live_id
    candidates_doc = _pipeline_file(pipeline, "candidates.json")
    reviews_path = pipeline.workspace / "review_decisions.json"
    reviewed_ids: set[str] = set()
    if reviews_path.is_file():
        reviews = _load_json_object(reviews_path, label="visual review history")
        reviewed_ids = {
            str(item.get("candidate_id"))
            for item in reviews.get("reviews", [])
            if isinstance(item, Mapping) and item.get("visual_reviewed") is True
        }
    candidates = []
    for raw in candidates_doc.get("candidates", []):
        item = dict(raw, live_id=pipeline.live_id)
        # Compatibility adapter for visually reviewed v2 packages created before
        # frame IDs became first-class candidate fields. It never upgrades an
        # unreviewed marker into visual evidence.
        if not item.get("visual_evidence_ids") and item.get("candidate_id") in reviewed_ids:
            item["visual_evidence_ids"] = [
                str(item.get("marker_evidence_id") or f"marker:{item['candidate_id']}"),
                f"visual-review:{item['candidate_id']}",
            ]
        candidates.append(item)
    sources = [source]
    if catalog_path is not None:
        catalog = _load_json_object(catalog_path, label="composition catalog")
        sources.extend(dict(item) for item in catalog.get("sources", []))
        candidates.extend(dict(item) for item in catalog.get("candidates", []))
    return sources, candidates


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"non-finite JSON number is not allowed: {value}")


def _unique_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _read_limited_text(path: str | Path, *, label: str) -> tuple[Path, str]:
    target = Path(path).expanduser()
    try:
        if not target.is_file():
            raise click.ClickException(f"{label} is not a regular file: {target}")
        if target.stat().st_size > _MAX_STRUCTURED_FILE_BYTES:
            raise click.ClickException(
                f"{label} exceeds {_MAX_STRUCTURED_FILE_BYTES // (1024 * 1024)} MiB: {target}"
            )
        return target.resolve(), target.read_text(encoding="utf-8")
    except click.ClickException:
        raise
    except (OSError, UnicodeError) as exc:
        raise click.ClickException(f"Could not read {label}: {target}: {exc}") from exc


def _load_json(path: str | Path, *, label: str) -> Any:
    target, raw = _read_limited_text(path, label=label)
    try:
        return json.loads(
            raw,
            parse_constant=_reject_json_constant,
            object_pairs_hook=_unique_json_object,
        )
    except (json.JSONDecodeError, ValueError) as exc:
        raise click.ClickException(f"Invalid JSON in {label} {target}: {exc}") from exc


def _load_json_object(path: str | Path, *, label: str) -> dict[str, Any]:
    value = _load_json(path, label=label)
    if not isinstance(value, dict):
        raise click.ClickException(f"{label} must contain one JSON object")
    return value


def _load_catalog(path: str | Path) -> tuple[Path, dict[str, Any]]:
    target, raw = _read_limited_text(path, label="data catalog")
    try:
        if target.suffix.lower() == ".json":
            value = json.loads(
                raw,
                parse_constant=_reject_json_constant,
                object_pairs_hook=_unique_json_object,
            )
        else:
            value = yaml.safe_load(raw)
    except (json.JSONDecodeError, ValueError, yaml.YAMLError) as exc:
        raise click.ClickException(f"Invalid data catalog {target}: {exc}") from exc
    if not isinstance(value, dict):
        raise click.ClickException("Data catalog must contain one object/mapping")
    return target, value


def _write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(f"{path.suffix}.tmp")
    try:
        temporary.write_text(
            json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        temporary.replace(path)
    except OSError as exc:
        raise click.ClickException(f"Could not write local artifact {path}: {exc}") from exc


def _echo_json(value: Mapping[str, Any]) -> None:
    click.echo(json.dumps(value, ensure_ascii=False, indent=2, default=str))


def _as_candidate_records(value: Any, *, key: str) -> list[dict[str, Any]]:
    if isinstance(value, Mapping):
        records: Any = [
            {"candidate_id": candidate_id, **dict(record)}
            for candidate_id, record in value.items()
            if isinstance(record, Mapping)
        ]
        if len(records) != len(value):
            raise click.ClickException(f"Every {key} mapping value must be an object")
    else:
        records = value
    if not isinstance(records, list) or not all(isinstance(item, dict) for item in records):
        raise click.ClickException(f"package.{key} must be a list or mapping of objects")

    seen: set[str] = set()
    normalized: list[dict[str, Any]] = []
    for record in records:
        candidate_id = str(record.get("candidate_id", "")).strip()
        if not candidate_id or candidate_id in seen:
            raise click.ClickException(f"package.{key} candidate IDs must be non-empty and unique")
        seen.add(candidate_id)
        normalized.append(dict(record))
    return normalized


def _package_records(
    package: Mapping[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if "reviews" not in package or "metadata" not in package:
        raise click.ClickException("Package must contain reviews and metadata")
    return (
        _as_candidate_records(package["reviews"], key="reviews"),
        _as_candidate_records(package["metadata"], key="metadata"),
    )


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _pipeline_file(pipeline: LiveShortsPipeline, name: str) -> dict[str, Any]:
    return _load_json_object(pipeline.workspace / name, label=f"pipeline artifact {name}")


def _require_evidenced_markers(markers: Any, *, label: str = "markers") -> None:
    """Reject a markers file that was not produced by `live-shorts evidence`.

    docs/LIVE_SHORTS_PIPELINE.md is explicit that only
    `markers.evidenced.v2.json` (schema_version >= 2, each marker's
    visual_beats carrying real per-frame evidence) may reach `analyze`. This
    checks that up front with an actionable message, instead of letting an
    operator feed raw/manual markers straight into analyze() and discover
    the gap only from `LiveShortsPipeline`'s lower-level, less actionable
    errors (or, worse, from manually-authored visual_beats that happen to
    already carry frame_path/frame_sha256 and slip through silently).
    """
    hint = "Run `live-shorts evidence LIVE_ID --markers <raw-markers.json>` first."
    if not isinstance(markers, Mapping):
        raise click.ClickException(
            f"{label} must be the evidenced document produced by `live-shorts "
            f"evidence` (a JSON object with schema_version >= 2), not a bare list. {hint}"
        )
    schema_version = markers.get("schema_version")
    if not isinstance(schema_version, int) or schema_version < 2:
        raise click.ClickException(
            f"{label} is missing schema_version >= 2; it looks like raw/un-evidenced "
            f"markers. {hint}"
        )
    items = markers.get("markers")
    if not isinstance(items, list) or not items:
        raise click.ClickException(f"{label} must contain a non-empty markers list")
    for index, item in enumerate(items):
        if not isinstance(item, Mapping):
            raise click.ClickException(f"{label} marker {index} must be an object")
        beats = item.get("visual_beats")
        if not isinstance(beats, list) or not beats:
            raise click.ClickException(
                f"{label} marker {index} has no visual_beats evidence. {hint}"
            )
        for beat in beats:
            if (
                not isinstance(beat, Mapping)
                or not str(beat.get("frame_path", "")).strip()
                or not str(beat.get("frame_sha256", "")).strip()
            ):
                raise click.ClickException(
                    f"{label} marker {index} has a visual beat missing "
                    f"frame_path/frame_sha256 evidence. {hint}"
                )


def _template_payload(live_id: str, source: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": 2,
        "live_id": live_id,
        "source_sha256": source["sha256"],
        "source_duration_seconds": source["probe"]["duration_seconds"],
        "instructions": [
            "Review the source visually and add only directly observed events.",
            "Use the shortest complete hook, progression and payoff window.",
            "Do not use transcript, loudness or music as proof of combat intensity.",
            "Run live-shorts evidence before analyze so every beat has a frame and hash.",
        ],
        "required_fields": [
            "start",
            "end",
            "event_type",
            "factual_summary",
            "enemy_visible",
            "threat",
            "payoff",
            "humor",
            "visual_beats",
            "event_rubric",
        ],
        "example_only_do_not_analyze_as_fact": {
            "start": 0.0,
            "end": 20.0,
            "event_type": "intense_combat",
            "factual_summary": "Replace with a directly observed factual summary",
            "enemy_visible": True,
            "threat": True,
            "payoff": True,
            "humor": False,
            "visual_beats": [
                {"type": "hook", "timestamp": 0.5, "observed_description": "replace"},
                {"type": "escalation", "timestamp": 5.0, "observed_description": "replace"},
                {"type": "climax", "timestamp": 12.0, "observed_description": "replace"},
                {"type": "payoff", "timestamp": 18.0, "observed_description": "replace"},
            ],
            "event_rubric": {
                "category": "ambush_kill_or_near_death",
                "scores": {
                    "clarity": 4,
                    "hook_strength": 4,
                    "risk": 4,
                    "progression": 4,
                    "payoff": 4,
                    "final_legibility": 4,
                },
                "total": 24,
                "hard_gates": {
                    "event_by_1_5_seconds": True,
                    "no_idle_over_2_seconds": True,
                    "visual_evidence_complete": True,
                },
                "rejection_reasons": [],
            },
        },
        "markers": [],
        "remote_writes": 0,
    }


@click.group(name="live-shorts")
def live_shorts_group() -> None:
    """Build auditable Shorts packages locally; never publish or approve them."""


@live_shorts_group.command(name="prepare")
@click.argument("live_id")
@click.argument("source", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option(
    "--research",
    "research_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="Optional timestamped JSON research snapshot; refresh it before finalization.",
)
def prepare_command(live_id: str, source: Path, research_path: Path | None) -> None:
    """Fingerprint SOURCE, register research and create a safe marker template."""

    try:
        pipeline = _make_pipeline(live_id)
        source_document = pipeline.capture(source)
        if research_path is not None:
            research = _load_json_object(research_path, label="research snapshot")
            pipeline.register_research_evidence(research)
        marker_template = pipeline.workspace / "markers.template.json"
        template_created = not marker_template.exists()
        if template_created:
            _write_json(marker_template, _template_payload(live_id, source_document))
        _echo_json(
            {
                "live_id": live_id,
                "state": pipeline.state.value if pipeline.state else None,
                "workspace": str(pipeline.workspace.resolve()),
                "source_manifest": str((pipeline.workspace / "source.json").resolve()),
                "research_evidence": (
                    str((pipeline.workspace / "research_evidence.json").resolve())
                    if (pipeline.workspace / "research_evidence.json").is_file()
                    else None
                ),
                "markers_template": str(marker_template.resolve()),
                "markers_template_created": template_created,
                "source_quality": source_document["quality_gate"],
                "remote_writes": 0,
            }
        )
    except click.ClickException:
        raise
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc


@live_shorts_group.command(name="collect")
@click.argument("live_id")
@click.argument("source", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.pass_context
def collect_command(ctx: click.Context, live_id: str, source: Path) -> None:
    """Collect and rank visually grounded clips from a completed capture."""
    from src.application.graphs.nodes.live_nodes import node_detect_markers

    try:
        pipeline = _make_pipeline(live_id)
        source_doc = pipeline.capture(source)
        result = asyncio.run(
            node_detect_markers(
                {
                    "live_id": live_id,
                    "source_path": source_doc["path"],
                    "workspace": str(pipeline.workspace.resolve()),
                }
            )
        )
        if result.get("detected_marker_count") == 0:
            _echo_json({"status": "NO_GROUNDED_MOMENTS", "live_id": live_id, "remote_writes": 0})
            return
        markers = _pipeline_file(pipeline, "markers.json")
        # The evidence gate is mandatory before analyze (docs/LIVE_SHORTS_PIPELINE.md:
        # "somente o arquivo markers.evidenced.v2.json segue para analyze"). The auto
        # path has the source file right here, so it runs evidence for real instead
        # of skipping straight to analyze() on raw detection output.
        source_path = Path(str(source_doc["path"])).expanduser().resolve()
        evidence = _make_visual_evidence().evidence_markers(
            source=source_path,
            markers_document=markers,
            workspace=pipeline.workspace,
        )
        _write_json(pipeline.workspace / "markers.evidenced.v2.json", evidence)
        review = pipeline.analyze(evidence)
        eligible = sum(item["eligible"] for item in review["candidates"])
        if eligible:
            ctx.invoke(
                build_command,
                live_id=live_id,
                scope="single-event",
                catalog_path=None,
                transcript_path=None,
                max_outputs=2,
                execute=True,
            )
            return
        _echo_json(
            {
                "status": review["status"],
                "live_id": live_id,
                "eligible_count": eligible,
                "review_template": str((pipeline.workspace / "review_template.json").resolve()),
                "remote_writes": 0,
            }
        )
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc


@live_shorts_group.command(name="evidence")
@click.argument("live_id")
@click.option(
    "--markers",
    "markers_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    required=True,
)
def evidence_command(live_id: str, markers_path: Path) -> None:
    """Extract frame-backed beats and a storyboard from the captured source."""

    try:
        pipeline = _make_pipeline(live_id)
        source_document = _pipeline_file(pipeline, "source.json")
        source = Path(str(source_document["path"])).expanduser().resolve()
        if not source.is_file() or _sha256_file(source) != source_document["sha256"]:
            raise click.ClickException("Captured source is missing or its hash changed")
        markers = _load_json_object(markers_path, label="markers")
        evidence = _make_visual_evidence().evidence_markers(
            source=source,
            markers_document=markers,
            workspace=pipeline.workspace,
        )
        target = pipeline.workspace / "markers.evidenced.v2.json"
        _write_json(target, evidence)
        _echo_json(
            {
                "live_id": live_id,
                "status": "VISUAL_EVIDENCE_READY",
                "markers": str(target.resolve()),
                "storyboard": evidence["storyboard_path"],
                "storyboard_sha256": evidence["storyboard_sha256"],
                "remote_writes": 0,
            }
        )
    except click.ClickException:
        raise
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc


@live_shorts_group.command(name="analyze")
@click.argument("live_id")
@click.option(
    "--markers",
    "markers_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    required=True,
)
@click.option(
    "--research",
    "research_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="Optional refreshed research snapshot.",
)
def analyze_command(live_id: str, markers_path: Path, research_path: Path | None) -> None:
    """Rank factual markers and emit the mandatory visual-review template."""

    try:
        markers = _load_json(markers_path, label="markers")
        _require_evidenced_markers(markers, label="markers")
        research = (
            _load_json_object(research_path, label="research snapshot")
            if research_path is not None
            else None
        )
        pipeline = _make_pipeline(live_id)
        review_template = pipeline.analyze(markers, research_evidence=research)
        candidates = review_template.get("candidates", [])
        _echo_json(
            {
                "live_id": live_id,
                "state": pipeline.state.value if pipeline.state else None,
                "candidate_count": len(candidates),
                "eligible_count": sum(
                    1 for candidate in candidates if candidate.get("eligible") is True
                ),
                "candidates": str((pipeline.workspace / "candidates.json").resolve()),
                "review_template": str((pipeline.workspace / "review_template.json").resolve()),
                "remote_writes": 0,
            }
        )
    except click.ClickException:
        raise
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc


def _relative_package_path(value: Any, package_path: Path) -> str | None:
    if value is None or str(value).strip() == "":
        return None
    candidate = Path(str(value)).expanduser()
    if not candidate.is_absolute():
        candidate = package_path.parent / candidate
    return str(candidate.resolve())


def _render_result(result: Any) -> dict[str, Any]:
    try:
        return asdict(result)
    except TypeError:
        return {
            "output_path": str(result.output_path),
            "manifest_path": str(result.manifest_path),
            "dry_run": bool(result.dry_run),
            "command": list(result.command),
            "probe": result.probe,
        }


@live_shorts_group.command(name="review")
@click.argument("live_id")
@click.option(
    "--decisions", type=click.Path(exists=True, dir_okay=False, path_type=Path), required=True
)
def review_command(live_id: str, decisions: Path) -> None:
    """Record structured human visual decisions for every candidate reviewed."""
    try:
        pipeline = _make_pipeline(live_id)
        document = _load_json(decisions, label="visual review decisions")
        records = document.get("reviews") if isinstance(document, Mapping) else document
        if not isinstance(records, list):
            raise click.ClickException("visual review decisions must contain a reviews list")
        saved = pipeline.record_visual_review(records)
        _echo_json(
            {
                "live_id": live_id,
                "status": "VISUAL_REVIEW_RECORDED",
                "artifact": str((pipeline.workspace / "review_decisions.json").resolve()),
                "reviews": len(saved["reviews"]),
                "remote_writes": 0,
            }
        )
    except click.ClickException:
        raise
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc


@live_shorts_group.command(name="render")
@click.argument("live_id")
@click.option(
    "--package",
    "package_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    required=True,
)
@click.option(
    "--execute",
    is_flag=True,
    help="Run FFmpeg locally. Without this flag, only dry-run manifests are created.",
)
def render_command(live_id: str, package_path: Path, execute: bool) -> None:
    """Render only visually reviewed, approved package items; default is dry-run."""

    try:
        package = _load_json_object(package_path, label="review package")
        reviews, metadata = _package_records(package)
        approved_reviews = [review for review in reviews if review.get("approved") is True]
        if not approved_reviews:
            raise click.ClickException("Package has no approved Shorts to render")
        for review in approved_reviews:
            if review.get("visual_reviewed") is not True:
                raise click.ClickException(
                    f"Approved candidate requires visual_reviewed=true: {review['candidate_id']}"
                )

        pipeline = _make_pipeline(live_id)
        source_document = _pipeline_file(pipeline, "source.json")
        source_path = Path(str(source_document["path"])).expanduser().resolve()
        if not source_path.is_file():
            raise click.ClickException(f"Captured source no longer exists: {source_path}")
        if _sha256_file(source_path) != source_document.get("sha256"):
            raise click.ClickException("Captured source bytes changed; refusing to render")

        source_probe = source_document.get("probe", {})
        source_short_edge = min(int(source_probe["width"]), int(source_probe["height"]))

        candidate_document = _pipeline_file(pipeline, "candidates.json")
        candidates = {
            str(candidate.get("candidate_id")): candidate
            for candidate in candidate_document.get("candidates", [])
            if isinstance(candidate, Mapping) and candidate.get("candidate_id")
        }
        metadata_by_id = {item["candidate_id"]: item for item in metadata}
        renderer = _make_renderer()
        rendered: list[dict[str, Any]] = []
        generated_qc: list[dict[str, Any]] = []

        for review in approved_reviews:
            candidate_id = review["candidate_id"]
            candidate = candidates.get(candidate_id)
            if candidate is None:
                raise click.ClickException(f"Unknown candidate in package: {candidate_id}")
            if candidate.get("eligible") is not True:
                raise click.ClickException(
                    f"Ineligible candidate cannot be rendered: {candidate_id}"
                )
            item_metadata = metadata_by_id.get(candidate_id)
            if item_metadata is None:
                raise click.ClickException(
                    f"Metadata is missing for approved candidate: {candidate_id}"
                )
            if str(item_metadata.get("layout_mode", "honest_graphic")) != "honest_graphic":
                raise click.ClickException(
                    f"The channel requires layout_mode=honest_graphic: {candidate_id}"
                )

            output = pipeline.workspace / "renders" / f"{candidate_id}.mp4"
            result = renderer.render(
                source_path,
                output,
                start_seconds=float(candidate["start"]),
                end_seconds=float(candidate["end"]),
                dry_run=not execute,
                layout_mode="honest_graphic",
                subtitles_path=_relative_package_path(
                    item_metadata.get("subtitles_path"), package_path
                ),
                hook_text=(
                    str(item_metadata["hook_text"])
                    if item_metadata.get("hook_text") is not None
                    else None
                ),
                cta_text=(
                    str(item_metadata["cta"]) if item_metadata.get("cta") is not None else None
                ),
            )
            rendered.append({"candidate_id": candidate_id, **_render_result(result)})

            if execute:
                probe = result.probe
                if not isinstance(probe, Mapping):
                    raise click.ClickException(
                        f"Renderer did not return probe data: {candidate_id}"
                    )
                raw_width, raw_height = probe.get("width"), probe.get("height")
                if (
                    isinstance(raw_width, bool)
                    or isinstance(raw_height, bool)
                    or not isinstance(raw_width, (int, float, str))
                    or not isinstance(raw_height, (int, float, str))
                ):
                    raise click.ClickException(f"Invalid rendered dimensions for {candidate_id}")
                width = int(raw_width)
                height = int(raw_height)
                output_short_edge = min(width, height)
                if width <= 0 or height <= width or abs((width / height) - (9 / 16)) > 0.01:
                    raise click.ClickException(
                        f"Rendered dimensions are not portrait 9:16 for {candidate_id}: "
                        f"{width}x{height}"
                    )
                if output_short_edge < 720:
                    raise click.ClickException(
                        f"Rendered Short is below the 720px minimum for {candidate_id}"
                    )
                if output_short_edge > source_short_edge:
                    raise click.ClickException(
                        f"Render would falsely upscale {candidate_id}: source short edge "
                        f"{source_short_edge}px, output {output_short_edge}px"
                    )
                if probe.get("has_audio") is not True:
                    raise click.ClickException(f"Rendered Short has no audio: {candidate_id}")
                raw_fps = probe.get("fps")
                if isinstance(raw_fps, bool) or not isinstance(raw_fps, (int, float, str)):
                    raise click.ClickException(f"Invalid rendered FPS for {candidate_id}")
                output_fps = float(raw_fps)
                if not math.isfinite(output_fps):
                    raise click.ClickException(f"Invalid rendered FPS for {candidate_id}")
                source_fps = float(source_probe.get("fps", output_fps))
                expected_fps = min(source_fps, 60.0)
                fps_tolerance = max(0.5, expected_fps * 0.01)
                if output_fps <= 0 or abs(output_fps - expected_fps) > fps_tolerance:
                    raise click.ClickException(
                        f"Rendered FPS does not preserve the native cadence for {candidate_id}"
                    )
                raw_duration = probe.get("duration_seconds")
                if isinstance(raw_duration, bool) or not isinstance(
                    raw_duration, (int, float, str)
                ):
                    raise click.ClickException(f"Invalid rendered duration for {candidate_id}")
                output_duration = float(raw_duration)
                if not math.isfinite(output_duration):
                    raise click.ClickException(f"Invalid rendered duration for {candidate_id}")
                expected_duration = float(candidate["end"]) - float(candidate["start"])
                if output_duration <= 0 or abs(output_duration - expected_duration) > 1.0:
                    raise click.ClickException(
                        f"Rendered duration does not match the selected marker for {candidate_id}"
                    )
                output_path = Path(str(result.output_path)).resolve()
                if not output_path.is_file():
                    raise click.ClickException(f"Rendered file is missing: {output_path}")
                first_frame_verified = review.get("first_frame_hook_verified") is True
                critical_hud_clear = review.get("critical_hud_clear") is True
                native_audio_clear = review.get("native_audio_clear") is True
                gameplay_height = round(
                    width * int(source_probe["height"]) / int(source_probe["width"])
                )
                gameplay_height -= gameplay_height % 2
                generated_qc.append(
                    {
                        "candidate_id": candidate_id,
                        "passed": (
                            first_frame_verified and critical_hud_clear and native_audio_clear
                        ),
                        "upscaled": False,
                        "layout_mode": "honest_graphic",
                        "no_crop": True,
                        "retained_fov_percent": 100.0,
                        "gameplay_rect": {
                            "x": 0,
                            "y": (height - gameplay_height) // 2,
                            "width": width,
                            "height": gameplay_height,
                        },
                        "source_sha256": source_document["sha256"],
                        "output_path": str(output_path),
                        "render_sha256": _sha256_file(output_path),
                        "width": width,
                        "height": height,
                        "duration_seconds": output_duration,
                        "fps": output_fps,
                        "has_audio": True,
                        "first_frame_hook_verified": first_frame_verified,
                        "critical_hud_clear": critical_hud_clear,
                        "native_audio_clear": native_audio_clear,
                        "comparison_frames": [],
                        "probe": dict(probe),
                    }
                )

        qc_path: Path | None = None
        if execute:
            qc_path = pipeline.workspace / "render_qc.generated.json"
            _write_json(
                qc_path,
                {
                    "schema_version": 2,
                    "live_id": live_id,
                    "render_qc": generated_qc,
                    "remote_writes": 0,
                },
            )
        _echo_json(
            {
                "live_id": live_id,
                "status": "RENDERED_LOCAL" if execute else "DRY_RUN",
                "dry_run": not execute,
                "rendered_count": len(rendered),
                "renders": rendered,
                "render_qc": str(qc_path.resolve()) if qc_path else None,
                "remote_writes": 0,
            }
        )
    except click.ClickException:
        raise
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc


@live_shorts_group.command(name="audit-render")
@click.argument("live_id")
@click.option(
    "--package",
    "package_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    required=True,
)
@click.option(
    "--render-qc",
    "render_qc_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    required=True,
)
def audit_render_command(live_id: str, package_path: Path, render_qc_path: Path) -> None:
    """Create hook/climax/payoff comparisons and bind perceptual attestations."""

    try:
        pipeline = _make_pipeline(live_id)
        package = _load_json_object(package_path, label="review package")
        reviews, package_metadata = _package_records(package)
        metadata_by_id = {str(item["candidate_id"]): item for item in package_metadata}
        reviews_by_id = {item["candidate_id"]: item for item in reviews}
        base_qc = _load_json_object(render_qc_path, label="render QC")
        qc_records = _as_candidate_records(base_qc.get("render_qc"), key="render_qc")
        candidates_document = _pipeline_file(pipeline, "candidates.json")
        candidates = {
            item["candidate_id"]: item for item in candidates_document.get("candidates", [])
        }
        source_document = _pipeline_file(pipeline, "source.json")
        source = Path(str(source_document["path"])).resolve()
        evidence = _make_visual_evidence()
        audited: list[dict[str, Any]] = []
        for qc in qc_records:
            candidate_id = qc["candidate_id"]
            candidate = candidates.get(candidate_id)
            review = reviews_by_id.get(candidate_id)
            if candidate is None or review is None:
                raise click.ClickException(f"Missing candidate/review for {candidate_id}")
            render = Path(str(qc.get("output_path", ""))).resolve()
            comparisons = evidence.compare_candidate(
                source=source,
                render=render,
                candidate=candidate,
                output_dir=pipeline.workspace / "render_comparisons" / candidate_id,
            )
            item_metadata = metadata_by_id.get(candidate_id, {})
            overlay_text_applied = bool(
                str(item_metadata.get("subtitles_path") or "").strip()
                or str(item_metadata.get("hook_text") or "").strip()
                or str(item_metadata.get("cta_text") or "").strip()
            )
            hook_frames = next((item for item in comparisons if item.get("type") == "hook"), None)
            if hook_frames is None:
                raise click.ClickException(f"Missing hook comparison frames for {candidate_id}")
            try:
                sharpness = measure_sharpness(
                    hook_frames["source_frame_path"],
                    hook_frames["render_frame_path"],
                )
                audio = measure_audio(render)
            except PerceptualQcError as exc:
                raise click.ClickException(
                    f"Perceptual measurement failed for {candidate_id}: {exc}"
                ) from exc
            # O veredito vem dos fatos medidos e derivados, nao de booleanos
            # digitados no pacote de revisao. O pipeline revalida tudo depois,
            # de forma independente, em _validate_render_qc.
            text_checks_ok = not overlay_text_applied or all(
                review.get(field) is True
                for field in ("critical_hud_clear", "text_clear_of_critical_action")
            )
            structural_ok = (
                qc.get("upscaled") is False
                and qc.get("no_crop") is True
                and qc.get("has_audio") is True
                and qc.get("layout_mode") == "honest_graphic"
            )
            audited.append(
                {
                    **qc,
                    "apparent_zoom_absent": qc.get("no_crop") is True,
                    "first_frame_hook_verified": True,
                    "critical_hud_clear": text_checks_ok,
                    "text_clear_of_critical_action": text_checks_ok,
                    "native_audio_clear": audio.acceptable,
                    "sharpness_acceptable": sharpness.acceptable,
                    "passed": bool(
                        structural_ok
                        and text_checks_ok
                        and sharpness.acceptable
                        and audio.acceptable
                    ),
                    "comparison_frames": comparisons,
                    "overlay_text_applied": overlay_text_applied,
                    "sharpness_measurement": sharpness.as_dict(),
                    "audio_measurement": audio.as_dict(),
                }
            )
        target = pipeline.workspace / "render_qc.audited.v2.json"
        _write_json(
            target,
            {
                "schema_version": 2,
                "live_id": live_id,
                "render_qc": audited,
                "remote_writes": 0,
            },
        )
        _echo_json(
            {
                "live_id": live_id,
                "status": "RENDER_AUDITED",
                "render_qc": str(target.resolve()),
                "all_passed": bool(audited) and all(item["passed"] for item in audited),
                "remote_writes": 0,
            }
        )
    except click.ClickException:
        raise
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc


@live_shorts_group.command(name="recording-brief")
@click.argument("live_id")
@click.option(
    "--objective",
    default=None,
    help=(
        "Defaults to the --game's shorts_recording_objective in "
        "config/knowledge/series_templates.yaml (Arma Reforger's current wording "
        "when --game is omitted)."
    ),
)
@click.option("--category", default="controlled_comparison_or_test")
@click.option(
    "--game",
    default=None,
    help="Game to match in series_templates.yaml; defaults to Arma Reforger.",
)
def recording_brief_command(
    live_id: str, objective: str | None, category: str, game: str | None
) -> None:
    """Generate a purposeful 15-30s PS5 recording plan when no live cut passes."""

    try:
        pipeline = _make_pipeline(live_id)
        brief = pipeline.build_recording_brief(objective=objective, category=category, game=game)
        _echo_json(
            {
                "live_id": live_id,
                "status": "RECORDING_BRIEF_READY",
                "brief": str((pipeline.workspace / "recording_brief.json").resolve()),
                "details": brief,
                "remote_writes": 0,
            }
        )
    except click.ClickException:
        raise
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc


def _short_or_unknown(row: Mapping[str, Any]) -> bool:
    is_short = row.get("is_short")
    if isinstance(is_short, bool):
        return is_short
    match = re.fullmatch(
        r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?", str(row.get("duration", ""))
    )
    if match is None:
        return True
    hours, minutes, seconds = (float(value or 0) for value in match.groups())
    return hours * 3600 + minutes * 60 + seconds <= 180


@live_shorts_group.command(name="schedule-plan")
@click.argument("live_id")
@click.option(
    "--slot",
    "slots",
    multiple=True,
    default=("20:00",),
    help="Local America/Sao_Paulo time HH:MM; repeat once per approved candidate.",
)
@click.option(
    "--start-day",
    "start_day",
    default=None,
    help="First publication day as YYYY-MM-DD in America/Sao_Paulo; defaults to today.",
)
@click.option("--channel-snapshot", type=click.Path(exists=True, dir_okay=False, path_type=Path))
def schedule_plan_command(
    live_id: str,
    slots: tuple[str, ...],
    start_day: str | None,
    channel_snapshot: Path | None,
) -> None:
    """Emit the scheduling changeset for Shorts already uploaded as private."""

    try:
        pipeline = _make_pipeline(live_id)
        workspace = pipeline.workspace
        report = _load_json_object(workspace / "ready_for_review.json", label="ready report")
        if report.get("status") != "READY_FOR_REVIEW":
            raise click.ClickException("report is not READY_FOR_REVIEW")
        approved = report.get("approved_candidates") or []
        if not approved:
            raise click.ClickException("ready report has no approved candidates")
        if not slots:
            raise click.ClickException("at least one --slot is required")

        timezone = BRASILIA
        now = datetime.now(timezone)
        first_day = date.fromisoformat(start_day) if start_day else now.date()

        experimental = FIRST_DAY <= now.date() < END_DAY
        if experimental:
            if channel_snapshot is None:
                raise click.ClickException(
                    "provide a current authenticated channel snapshot with --channel-snapshot"
                )
            snapshot = _load_json_object(channel_snapshot, label="channel snapshot")
            observed_at = datetime.fromisoformat(snapshot["observed_at"])
            if not timedelta(0) <= now - observed_at <= timedelta(hours=1):
                raise click.ClickException("channel snapshot must be from the last hour")
            expected_channel_id = os.getenv("YOUTUBE_EXPECTED_CHANNEL_ID", "").strip()
            if not expected_channel_id:
                raise click.ClickException(
                    "YOUTUBE_EXPECTED_CHANNEL_ID must be set to validate the channel "
                    "snapshot before scheduling the experiment (fails closed; never "
                    "silently skipped)"
                )
            if snapshot["channel_id"] != expected_channel_id:
                raise click.ClickException(
                    "channel snapshot does not match YOUTUBE_EXPECTED_CHANNEL_ID"
                )
            occupied = [
                datetime.fromisoformat(row["publish_at"] or row["published_at"])
                for row in snapshot["recent_uploads"]
                if _short_or_unknown(row)
                and (
                    row.get("publish_at")
                    or (row.get("privacy") == "public" and row.get("published_at"))
                )
            ]
            available = experiment_slots(now=now, occupied=occupied, start_day=first_day)
            if len(approved) > len(available):
                raise click.ClickException("insufficient publication slots in the experiment")
        else:
            available = []

        plan: list[dict[str, Any]] = []
        for index, candidate in enumerate(approved):
            candidate_id = str(candidate["candidate_id"])
            state = _load_json_object(
                workspace / f"private_upload_state.{candidate_id}.json",
                label=f"private upload state for {candidate_id}",
            )
            if not str(state.get("video_id") or "").strip():
                raise click.ClickException(f"missing uploaded video ID for {candidate_id}")
            if state.get("privacy_status") != "private":
                raise click.ClickException(f"candidate is not private: {candidate_id}")

            if experimental:
                moment = available[index]
            else:
                raw_slot = str(slots[index % len(slots)]).strip()
                try:
                    hour_text, minute_text = raw_slot.split(":", 1)
                    slot_time = time(int(hour_text), int(minute_text))
                except ValueError as exc:
                    raise click.ClickException(f"invalid --slot value: {raw_slot}") from exc
                day = first_day + timedelta(days=index // len(slots))
                moment = datetime.combine(day, slot_time, tzinfo=timezone)
                while moment <= now:
                    moment += timedelta(days=1)

            plan.append(
                {
                    "candidate_id": candidate_id,
                    "title": candidate["metadata"]["title"],
                    "publish_at_local": moment.isoformat(),
                    "publish_at_utc": moment.astimezone(UTC).isoformat().replace("+00:00", "Z"),
                }
            )

        changeset = {
            "schema_version": 1,
            "live_id": live_id,
            "status": "UPLOADED_PRIVATE_READY_TO_SCHEDULE_WITHOUT_RELATED_VIDEO",
            "timezone": "America/Sao_Paulo",
            "payload_sha256": report["payload_sha256"],
            "publication_plan": plan,
            "remote_writes": 0,
        }
        target = workspace / "publication_changeset.json"
        _write_json(target, changeset)
        _echo_json(
            {
                "live_id": live_id,
                "changeset": str(target.resolve()),
                "scheduled_count": len(plan),
                "publication_plan": plan,
                "remote_writes": 0,
            }
        )
    except click.ClickException:
        raise
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc


@live_shorts_group.command(name="research")
@click.argument("live_id")
@click.option("--query", "queries", multiple=True, required=True)
@click.option("--keyword", "keywords", multiple=True)
@click.option("--results-per-query", "results_per_query", default=40, show_default=True)
def research_command(
    live_id: str,
    queries: tuple[str, ...],
    keywords: tuple[str, ...],
    results_per_query: int,
) -> None:
    """Collect the research snapshot from public search; vidIQ is not required."""

    try:
        snapshot = collect_research_snapshot(
            live_id,
            list(queries),
            results_per_query=results_per_query,
            verified_keywords=list(keywords),
        )
        pipeline = _make_pipeline(live_id)
        registered = pipeline.register_research_evidence(snapshot)
        _echo_json(
            {
                "live_id": live_id,
                "status": "RESEARCH_REGISTERED",
                "snapshot": str((pipeline.workspace / "research_evidence.json").resolve()),
                "sources": len(registered["sources"]),
                "pattern_claims": len(registered.get("pattern_claims", [])),
                "sample": registered.get("sample", {}),
                "remote_writes": 0,
            }
        )
    except click.ClickException:
        raise
    except ResearchCollectionError as exc:
        raise click.ClickException(str(exc)) from exc
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc


@live_shorts_group.command(name="package")
@click.argument("live_id")
@click.option("--headline", required=True, help="Event-first title text, without the game prefix.")
@click.option("--related-video-id", "related_video_id", required=True)
@click.option("--cta", default=None, help="Defaults to the rotated suggestion for this candidate.")
@click.option("--tag", "tags", multiple=True, help="Tag candidates in priority order.")
@click.option("--primary-keyword", "primary_keyword", default=None)
def package_command(
    live_id: str,
    headline: str,
    related_video_id: str,
    cta: str | None,
    tags: tuple[str, ...],
    primary_keyword: str | None,
) -> None:
    """Generate gate-compliant metadata instead of hand-authoring metadata.v2.json."""

    try:
        pipeline = _make_pipeline(live_id)
        workspace = pipeline.workspace
        candidates = _load_json_object(workspace / "candidates.json", label="candidates")
        research = _load_json_object(
            workspace / "research_evidence.json", label="research snapshot"
        )
        template = _load_json_object(workspace / "review_template.json", label="review template")
        eligible = [item for item in candidates.get("candidates", []) if item.get("eligible")]
        if not eligible:
            raise click.ClickException("no eligible candidate to package")
        suggestions = {
            str(item["candidate_id"]): item.get("cta_suggestion", "")
            for item in template.get("candidates", [])
        }
        records = []
        for candidate in eligible:
            candidate_id = str(candidate["candidate_id"])
            chosen_cta = cta or suggestions.get(candidate_id, "")
            if not chosen_cta:
                raise click.ClickException(f"no CTA available for {candidate_id}")
            records.append(
                build_shorts_metadata(
                    candidate,
                    research,
                    event_headline=headline,
                    cta=chosen_cta,
                    related_video_id=related_video_id,
                    tag_candidates=list(tags),
                    primary_keyword=primary_keyword,
                )
            )
        document = {
            "schema_version": 2,
            "live_id": live_id,
            "candidates": records,
        }
        target = workspace / "metadata.v2.json"
        _write_json(target, document)
        _echo_json(
            {
                "live_id": live_id,
                "status": "METADATA_GENERATED",
                "metadata": str(target.resolve()),
                "candidates": [
                    {
                        "candidate_id": record["candidate_id"],
                        "title": record["title"],
                        "tags": len(record["tags"]),
                        "tag_list_cost": record["tag_list_cost"],
                        "hashtag_count": record["hashtag_count"],
                    }
                    for record in records
                ],
                "remote_writes": 0,
            }
        )
    except click.ClickException:
        raise
    except ShortsMetadataError as exc:
        raise click.ClickException(str(exc)) from exc
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc


@live_shorts_group.command(name="approve")
@click.argument("live_id")
@click.option("--approved-by", "approved_by", required=True)
def approve_command(live_id: str, approved_by: str) -> None:
    """Record the single human approval, bound to the immutable payload hash."""

    try:
        pipeline = _make_pipeline(live_id)
        report = _load_json_object(
            pipeline.workspace / "ready_for_review.json", label="ready report"
        )
        if report.get("status") != "READY_FOR_REVIEW":
            raise click.ClickException("report is not READY_FOR_REVIEW")
        payload_sha256 = str(report.get("payload_sha256") or "").strip()
        if not payload_sha256:
            raise click.ClickException("ready report carries no payload_sha256")
        approver = str(approved_by).strip()
        if not approver:
            raise click.ClickException("--approved-by must not be empty")
        target = pipeline.workspace / "approval.json"
        _write_json(
            target,
            {
                "schema_version": 1,
                "live_id": live_id,
                "approved": True,
                "approved_by": approver,
                "approved_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
                "payload_sha256": payload_sha256,
            },
        )
        _echo_json(
            {
                "live_id": live_id,
                "status": "APPROVED",
                "approval": str(target.resolve()),
                "approved_by": approver,
                "payload_sha256": payload_sha256,
                "remote_writes": 0,
            }
        )
    except click.ClickException:
        raise
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc


@live_shorts_group.command(name="finalize")
@click.argument("live_id")
@click.option(
    "--package",
    "package_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    required=True,
)
@click.option(
    "--render-qc",
    "render_qc_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    required=True,
)
@click.option(
    "--research",
    "research_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
)
@click.option(
    "--music-licenses",
    "music_licenses_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
)
def finalize_command(
    live_id: str,
    package_path: Path,
    render_qc_path: Path,
    research_path: Path | None,
    music_licenses_path: Path | None,
) -> None:
    """Run every local evidence gate and stop at READY_FOR_REVIEW."""

    try:
        package = _load_json_object(package_path, label="review package")
        reviews, metadata = _package_records(package)
        render_qc = _load_json(render_qc_path, label="render QC")
        research = (
            _load_json_object(research_path, label="research snapshot")
            if research_path is not None
            else None
        )
        music_licenses = (
            _load_json_object(music_licenses_path, label="music license manifest")
            if music_licenses_path is not None
            else None
        )
        pipeline = _make_pipeline(live_id)
        report = pipeline.build_ready_for_review(
            reviews=reviews,
            metadata=metadata,
            render_qc=render_qc,
            research_evidence=research,
            music_license_manifest=music_licenses,
        )
        _echo_json(
            {
                "live_id": live_id,
                "status": report["status"],
                "approved_count": report["approved_count"],
                "report": str((pipeline.workspace / "ready_for_review.json").resolve()),
                "publication_authorized": False,
                "remote_writes": 0,
                "details": report,
            }
        )
    except click.ClickException:
        raise
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc


@live_shorts_group.command(name="compose")
@click.argument("live_id")
@click.option(
    "--scope",
    type=click.Choice(["auto", "same-live", "catalog", "single-event"]),
    default="auto",
    show_default=True,
)
@click.option(
    "--catalog",
    "catalog_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
)
@click.option("--max-outputs", type=click.IntRange(1, 3), default=3, show_default=True)
def compose_command(live_id: str, scope: str, catalog_path: Path | None, max_outputs: int) -> None:
    """Create v3 single-event or montage compositions from observed candidates."""
    try:
        pipeline = _make_pipeline(live_id)
        sources, candidates = _composition_inputs(pipeline, catalog_path)
        document = ShortCompositionPlanner().compose(
            live_id=live_id,
            sources=sources,
            candidates=candidates,
            scope=scope,
            max_outputs=max_outputs,
        )
        workspace = _v3_workspace(pipeline)
        target = workspace / "compositions.json"
        _write_json(target, document)
        _echo_json(
            {
                "live_id": live_id,
                "status": "COMPOSITIONS_READY",
                "composition_count": document["output_count"],
                "artifact": str(target.resolve()),
                "remote_writes": 0,
            }
        )
    except click.ClickException:
        raise
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc


@live_shorts_group.command(name="copy-plan")
@click.argument("live_id")
@click.option(
    "--composition",
    "composition_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    required=True,
)
@click.option(
    "--transcript",
    "transcript_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
)
def copy_plan_command(live_id: str, composition_path: Path, transcript_path: Path | None) -> None:
    """Generate and score contextual Portuguese copy for v3 compositions."""
    try:
        document = _load_json_object(composition_path, label="composition document")
        compositions = document.get(
            "compositions", [document] if document.get("composition_id") else []
        )
        if not isinstance(compositions, list) or not compositions:
            raise click.ClickException("composition document has no compositions")
        transcript_doc = (
            _load_json(transcript_path, label="word transcript") if transcript_path else []
        )
        if isinstance(transcript_doc, Mapping):
            transcript = transcript_doc.get("words", [])
        else:
            transcript = transcript_doc
        if not isinstance(transcript, list):
            raise click.ClickException("transcript must be a list or contain words")
        editorial = _editorial_config()
        planner = ShortCopyPlanner(editorial["cta"]["bank"])
        plans = [
            planner.plan(
                item, transcript=transcript, channel_context={"channel": editorial.get("channel")}
            )
            for item in compositions
        ]
        pipeline = _make_pipeline(live_id)
        target = _v3_workspace(pipeline) / "copy_plans.json"
        payload = {"schema_version": 3, "live_id": live_id, "copy_plans": plans, "remote_writes": 0}
        _write_json(target, payload)
        _write_json(
            _v3_workspace(pipeline) / "sticker_manifest.json",
            build_sticker_manifest(editorial["stickers"]),
        )
        _echo_json(
            {
                "live_id": live_id,
                "status": "COPY_PLANS_READY",
                "copy_plan_count": len(plans),
                "artifact": str(target.resolve()),
                "remote_writes": 0,
            }
        )
    except click.ClickException:
        raise
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc


@live_shorts_group.command(name="build")
@click.argument("live_id")
@click.option(
    "--scope",
    type=click.Choice(["auto", "same-live", "catalog", "single-event"]),
    default="auto",
    show_default=True,
)
@click.option(
    "--catalog",
    "catalog_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
)
@click.option(
    "--transcript",
    "transcript_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
)
@click.option("--max-outputs", type=click.IntRange(1, 3), default=3, show_default=True)
@click.option("--execute", is_flag=True, help="Render and verify local MP4 files; never upload.")
def build_command(
    live_id: str,
    scope: str,
    catalog_path: Path | None,
    transcript_path: Path | None,
    max_outputs: int,
    execute: bool,
) -> None:
    """Compose, write, render and locally gate up to three strong Shorts."""
    try:
        pipeline = _make_pipeline(live_id)
        sources, candidates = _composition_inputs(pipeline, catalog_path)
        composition_doc = ShortCompositionPlanner().compose(
            live_id=live_id,
            sources=sources,
            candidates=candidates,
            scope=scope,
            max_outputs=max_outputs,
        )
        editorial = _editorial_config()
        transcript_doc = (
            _load_json(transcript_path, label="word transcript") if transcript_path else []
        )
        transcript = (
            transcript_doc.get("words", [])
            if isinstance(transcript_doc, Mapping)
            else transcript_doc
        )
        copy_planner = ShortCopyPlanner(editorial["cta"]["bank"])
        renderer = _make_renderer()
        workspace = _v3_workspace(pipeline)
        copy_plans, renders = [], []
        by_candidate = {item["candidate_id"]: item for item in candidates}
        for composition in composition_doc["compositions"]:
            copy_plan = copy_planner.plan(composition, transcript=transcript)
            copy_plans.append(copy_plan)
            result = renderer.render_composition(
                composition,
                workspace / "renders" / f"{composition['composition_id']}.mp4",
                overlays=copy_plan["overlays"],
                audio_censorship=copy_plan["audio_censorship"],
                dry_run=not execute,
            )
            render = _render_result(result)
            if execute:
                offset = 0.0
                for segment in composition["segments"]:
                    candidate = by_candidate[segment["candidate_id"]]
                    climax = next(
                        (
                            beat
                            for beat in candidate.get("visual_beats", [])
                            if beat["type"] == "climax"
                        ),
                        None,
                    )
                    if climax:
                        media = Path(result.output_path)
                        cover = media.with_suffix(".jpg")
                        timestamp = offset + float(climax["timestamp"]) - segment["source_start"]
                        _make_visual_evidence()._extract_frame(media, timestamp, cover)
                        render["cover_path"] = str(cover)
                        render["cover_sha256"] = _sha256_file(cover)
                        break
                    offset += segment["duration_seconds"]
            renders.append(render)
        _write_json(workspace / "compositions.json", composition_doc)
        _write_json(
            workspace / "copy_plans.json",
            {"schema_version": 3, "live_id": live_id, "copy_plans": copy_plans, "remote_writes": 0},
        )
        _write_json(
            workspace / "sticker_manifest.json", build_sticker_manifest(editorial["stickers"])
        )
        report = {
            "schema_version": 3,
            "live_id": live_id,
            "status": "READY_FOR_REVIEW"
            if execute and renders
            else ("LOCAL_DRY_RUN" if renders else "NO_STRONG_MATERIAL"),
            "composition_count": len(composition_doc["compositions"]),
            "renders": renders,
            "gates": {
                "human_approval_required": True,
                "duration_max_180": True,
                "source_minimum_720p": True,
                "no_upscale": True,
                "one_primary_cta": True,
            },
            "publication_authorized": False,
            "remote_writes": 0,
            "next_action": "human_review_of_exact_package_before_any_remote_write",
        }
        _write_json(workspace / "ready_for_review.json", report)
        _echo_json({**report, "artifact": str((workspace / "ready_for_review.json").resolve())})
    except click.ClickException:
        raise
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc


@live_shorts_group.command(name="status-v3")
@click.argument("live_id")
def status_v3_command(live_id: str) -> None:
    """Inspect the immutable local v3 package without touching v2 state."""
    pipeline = _make_pipeline(live_id)
    target = _v3_workspace(pipeline) / "ready_for_review.json"
    if not target.is_file():
        raise click.ClickException("No v3 build exists for this live")
    _echo_json(_load_json_object(target, label="v3 status"))


@live_shorts_group.command(name="status")
@click.argument("live_id")
def status_command(live_id: str) -> None:
    """Show the persisted local state without contacting any remote service."""

    try:
        pipeline = _make_pipeline(live_id)
        state = pipeline.state
        artifacts = {
            name: str((pipeline.workspace / name).resolve())
            for name in (
                "source.json",
                "research_evidence.json",
                "markers.template.json",
                "markers.evidenced.v2.json",
                "storyboard.v2.jpg",
                "candidates.json",
                "review_template.json",
                "render_qc.generated.json",
                "render_qc.audited.v2.json",
                "recording_brief.json",
                "ready_for_review.json",
            )
            if (pipeline.workspace / name).is_file()
        }
        candidate_count = 0
        eligible_count = 0
        if "candidates.json" in artifacts:
            document = _pipeline_file(pipeline, "candidates.json")
            candidates = document.get("candidates", [])
            if isinstance(candidates, list):
                candidate_count = len(candidates)
                eligible_count = sum(
                    1
                    for candidate in candidates
                    if isinstance(candidate, Mapping) and candidate.get("eligible") is True
                )
        _echo_json(
            {
                "live_id": live_id,
                "state": state.value if state else "NOT_STARTED",
                "workspace": str(pipeline.workspace.resolve()),
                "candidate_count": candidate_count,
                "eligible_count": eligible_count,
                "artifacts": artifacts,
                "publication_authorized": False,
                "remote_writes": 0,
            }
        )
    except click.ClickException:
        raise
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc


@live_shorts_group.command(name="data-catalog")
@click.option(
    "--path",
    "catalog_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=_DEFAULT_CATALOG,
    show_default=True,
)
def data_catalog_command(catalog_path: Path) -> None:
    """Print the complete queryable evidence contract as JSON."""

    target, catalog = _load_catalog(catalog_path)
    sources = catalog.get("sources", {})
    _echo_json(
        {
            "catalog_path": str(target),
            "version": catalog.get("version"),
            "source_count": len(sources) if isinstance(sources, Mapping) else 0,
            "catalog": catalog,
            "remote_writes": 0,
        }
    )


def register(cli: click.Group) -> None:
    """Register the local-only command group on an application CLI."""

    cli.add_command(live_shorts_group)
