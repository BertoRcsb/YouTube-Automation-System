"""CLI for inspecting and cleaning up local video/render storage.

This module never performs a live YouTube network call: eligibility checks
here are "best-effort from already-stored local state" (the run's recorded
``remote_fingerprint`` / verification outputs). A later integration phase may
add a `--live` style option that refreshes the remote snapshot via an
authenticated YouTubeClient before planning cleanup.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import click

from src.application.services.storage_cleanup import (
    CleanupPolicy,
    StorageCleanup,
    expire_archive_entries,
    load_run_state,
    resume_deferred_cleanups,
    verify_remote_publication,
)


@click.group(name="storage")
def storage_group() -> None:
    """Inspect and clean up local video/render storage."""


def _storage_root() -> Path:
    return Path(os.getenv("STORAGE_PATH", "./storage"))


def _historical_details_status(view: Any) -> tuple[dict, dict]:
    """Reconstructs a details/status pair from a run's stored
    remote_fingerprint, since this CLI has no live YouTube client wiring in
    this phase. Falls back to empty dicts, which correctly fails the
    eligibility check and is reported as NOT_ELIGIBLE."""
    fingerprint = view.get("remote_fingerprint") or {}
    details = fingerprint.get("details") or {}
    status = fingerprint.get("status") or {}
    return details, status


def _print_items(items: list) -> None:
    if not items:
        click.echo("(no items)")
        return
    for item in items:
        click.echo(
            f"{item.kind:20s} {item.action:8s} {item.size_bytes:>12d}B  {item.path}"
            + (f"  [{item.reason}]" if item.reason else "")
        )


def _plan_for_run(cleanup: StorageCleanup, view: Any) -> tuple[bool, list[str], list]:
    details, status = _historical_details_status(view)
    eligible, reasons = verify_remote_publication(view, details, status)
    items = list(cleanup.plan_intermediates(view))
    if eligible:
        items += cleanup.plan_after_publish(view)
    return eligible, reasons, items


@storage_group.command(name="cleanup")
@click.option("--run-id", default=None)
@click.option("--live-capture", default=None, help="Cleanup a live capture directory by its ID")
@click.option(
    "--all-published",
    is_flag=True,
    default=False,
    help="Cleanup all live capture directories with PUBLICATION.json",
)
@click.option("--all-completed", is_flag=True, default=False)
@click.option("--sweep-abandoned", is_flag=True, default=False)
@click.option("--older-than-days", default=None, type=int)
@click.option("--tmp", is_flag=True, default=False)
@click.option(
    "--resume-deferred",
    is_flag=True,
    default=False,
    help="Resume cleanups deferred by grace period",
)
@click.option(
    "--expire-archive", is_flag=True, default=False, help="Expire archived files exceeding TTL"
)
@click.option("--dry-run", is_flag=True, default=None)
@click.option("--archive", is_flag=True, default=False)
@click.option("--force", is_flag=True, default=False)
@click.option(
    "--execute",
    is_flag=True,
    default=False,
    help="Execute deletion for live-capture targets (safety flag)",
)
@click.option("--json", "as_json", is_flag=True, default=False)
def storage_cleanup_cmd(
    run_id: str | None,
    live_capture: str | None,
    all_published: bool,
    all_completed: bool,
    sweep_abandoned: bool,
    older_than_days: int | None,
    tmp: bool,
    resume_deferred: bool,
    expire_archive: bool,
    dry_run: bool | None,
    archive: bool,
    force: bool,
    execute: bool,
    as_json: bool,
) -> None:
    """Plan and optionally execute local storage cleanup.

    Dry-run default logic (documented here for auditability): if the caller
    passes --dry-run explicitly, that value is respected. Otherwise, if no
    explicit target (--run-id, --live-capture) was given, default to dry-run=True
    for safety (broad sweeps are conservative by default). If no --dry-run was
    passed but an explicit target WAS given, default to dry-run=False for
    --run-id (existing behavior), but NEW targets (--live-capture, --all-published)
    require explicit --execute flag for safety.

    --force only skips the grace-period deferral; it never overrides the
    verify_remote_publication eligibility check itself.
    """
    # Determine effective dry_run for existing targets (run_id)
    dry_run_effective = True if (dry_run is None and run_id is None) else bool(dry_run)

    # For new live-capture targets: require explicit --execute unless --dry-run passed
    live_capture_dry_run = dry_run if dry_run is not None else (not execute)

    policy = CleanupPolicy.from_env()
    if archive:
        policy.mode = "archive"
    if force:
        policy.grace_hours = 0.0

    storage_root = _storage_root()
    cleanup = StorageCleanup(storage_root=storage_root, policy=policy)

    did_something = False

    if live_capture:
        did_something = True
        capture_dir = storage_root / "live_capture" / live_capture
        if not capture_dir.exists():
            click.echo(f"Live capture directory not found: {capture_dir}", err=True)
            raise SystemExit(1)
        items = cleanup.plan_live_capture(capture_dir)
        if not items:
            click.echo(f"No items eligible for cleanup in {live_capture}")
            raise SystemExit(1)
        report = cleanup.execute(items, dry_run=live_capture_dry_run, store=None)
        if as_json:
            click.echo(json.dumps(report.to_dict(), indent=2))
        else:
            _print_items(report.items)
            click.echo(
                f"freed_bytes={report.freed_bytes} dry_run={live_capture_dry_run} errors={report.errors}"
            )

    if all_published:
        did_something = True
        capture_base = storage_root / "live_capture"
        if not capture_base.exists():
            click.echo("No live_capture directory found")
            raise SystemExit(1)
        for capture_dir in sorted(capture_base.iterdir()):
            if not capture_dir.is_dir():
                continue
            pub_file = capture_dir / "PUBLICATION.json"
            if not pub_file.exists():
                continue
            items = cleanup.plan_live_capture(capture_dir)
            if not items:
                continue
            click.echo(f"--- live capture {capture_dir.name} ---")
            report = cleanup.execute(items, dry_run=live_capture_dry_run, store=None)
            if as_json:
                click.echo(json.dumps(report.to_dict(), indent=2))
            else:
                _print_items(report.items)
                click.echo(f"freed_bytes={report.freed_bytes}")

    if resume_deferred:
        did_something = True
        stats = resume_deferred_cleanups(storage_root, policy)
        click.echo(json.dumps(stats, indent=2))

    if expire_archive:
        did_something = True
        stats = expire_archive_entries(storage_root, policy)
        click.echo(json.dumps(stats, indent=2))

    if run_id:
        did_something = True
        view = load_run_state(storage_root, run_id)
        if view is None:
            click.echo(f"No state found for run {run_id}", err=True)
            raise SystemExit(1)
        eligible, reasons, items = _plan_for_run(cleanup, view)
        if not eligible:
            click.echo(f"Run {run_id} is NOT eligible for after-publish cleanup: {reasons}")
            # Intermediates-only plan may still be presented to the operator.
            if not items:
                raise SystemExit(1)
        report = cleanup.execute(items, dry_run=dry_run_effective, store=view)
        if as_json:
            click.echo(json.dumps(report.to_dict(), indent=2))
        else:
            _print_items(report.items)
            click.echo(
                f"freed_bytes={report.freed_bytes} dry_run={dry_run_effective} errors={report.errors}"
            )
        if not eligible and not items:
            raise SystemExit(1)

    if sweep_abandoned:
        did_something = True
        plan = cleanup.plan_abandoned(older_than_days=older_than_days)
        for abandoned_run_id, items in plan.items():
            click.echo(f"--- abandoned run {abandoned_run_id} ---")
            if dry_run_effective:
                report = cleanup.execute(items, dry_run=True)
            else:
                view = load_run_state(storage_root, abandoned_run_id)
                report = cleanup.execute(items, dry_run=False, store=view)
            if as_json:
                click.echo(json.dumps(report.to_dict(), indent=2))
            else:
                _print_items(report.items)
                click.echo(f"freed_bytes={report.freed_bytes}")

    if tmp:
        did_something = True
        items = cleanup.plan_tmp_shorts()
        report = cleanup.execute(items, dry_run=dry_run_effective)
        if as_json:
            click.echo(json.dumps(report.to_dict(), indent=2))
        else:
            _print_items(report.items)
            click.echo(f"freed_bytes={report.freed_bytes} dry_run={dry_run_effective}")

    if all_completed:
        did_something = True
        runs_root = storage_root / "pipeline_runs"
        if runs_root.exists():
            for run_dir in sorted(runs_root.iterdir()):
                if not run_dir.is_dir():
                    continue
                view = load_run_state(storage_root, run_dir.name)
                if view is None:
                    continue
                eligible, reasons, items = _plan_for_run(cleanup, view)
                if not eligible:
                    continue
                report = cleanup.execute(items, dry_run=dry_run_effective, store=view)
                click.echo(f"--- run {run_dir.name} ---")
                if as_json:
                    click.echo(json.dumps(report.to_dict(), indent=2))
                else:
                    _print_items(report.items)
                    click.echo(f"freed_bytes={report.freed_bytes}")

    if not did_something:
        click.echo(storage_cleanup_cmd.get_help(click.Context(storage_cleanup_cmd)))
        raise SystemExit(1)


@storage_group.command(name="verify")
@click.option("--run-id", required=True)
def storage_verify_cmd(run_id: str) -> None:
    """Prints the eligibility verdict for a run using only the historical
    remote_fingerprint-derived details/status (read-only, no live network
    call in this phase)."""
    storage_root = _storage_root()
    view = load_run_state(storage_root, run_id)
    if view is None:
        click.echo(f"No state found for run {run_id}", err=True)
        raise SystemExit(1)
    details, status = _historical_details_status(view)
    eligible, reasons = verify_remote_publication(view, details, status)
    click.echo(json.dumps({"run_id": run_id, "eligible": eligible, "reasons": reasons}, indent=2))
    if not eligible:
        raise SystemExit(1)


@storage_group.command(name="usage")
def storage_usage_cmd() -> None:
    """Reports disk usage per top-level storage/ subdirectory, the 20 largest
    files anywhere under storage/, and a count of files not owned by the
    current user (a rough proxy for files that may need container-level
    permissions to delete)."""
    storage_root = _storage_root()
    if not storage_root.exists():
        click.echo(f"storage root does not exist: {storage_root}")
        return

    dir_sizes: dict[str, int] = {}
    all_files: list[tuple[int, Path]] = []
    not_owned = 0
    current_uid = os.getuid() if hasattr(os, "getuid") else None

    for top in sorted(storage_root.iterdir()):
        if not top.is_dir():
            continue
        total = 0
        for path in top.rglob("*"):
            if not path.is_file():
                continue
            try:
                stat = path.stat()
            except OSError:
                continue
            total += stat.st_size
            all_files.append((stat.st_size, path))
            if current_uid is not None and stat.st_uid != current_uid:
                not_owned += 1
        dir_sizes[top.name] = total

    click.echo("Top-level directory sizes:")
    for name, size in sorted(dir_sizes.items(), key=lambda kv: kv[1], reverse=True):
        click.echo(f"  {name:30s} {size:>14d} bytes")

    click.echo("\nLargest 20 files:")
    for size, path in sorted(all_files, key=lambda kv: kv[0], reverse=True)[:20]:
        click.echo(f"  {size:>14d}  {path}")

    click.echo(f"\nFiles not owned by current uid ({current_uid}): {not_owned}")


def register(cli: click.Group) -> None:
    cli.add_command(storage_group)
