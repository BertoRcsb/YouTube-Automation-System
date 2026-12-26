"""Architecture ratchet for direct YouTube remote writes.

Only the authorized production callers may import PublicationGateway: the live
session CLI, the daily publication service and the pipeline CLI, whose remote
writes are gated by OrderLedger authorization and readback (origins.md,
"Escrita remota e publicação"). Any new caller must be added here deliberately.
Legacy scripts may retain their historical implementation for audit, but their
entrypoints must stop through the shared fail-closed handoff before running.
"""

import ast
from pathlib import Path

ROOT = Path(__file__).parents[2]
REMOTE_CLIENT_MODULES = {
    "src.infrastructure.youtube.youtube_client",
    "src.infrastructure.youtube.youtube_oauth",
}
READ_ONLY_REMOTE_SCRIPTS = {
    # Fetches channel/playlist data only; no mutation calls.
    "scripts/audit_channel_playlists_readonly.py",
    # Collects public/Analytics metrics and updates only the local experiment ledger.
    "scripts/monitor_shorts_experiment.py",
}
# Production modules allowed to import PublicationGateway. Each one routes remote
# writes through OrderLedger authorization (live ativa / publicar / live finalizada)
# and readback. A new module importing the gateway fails the ratchet below.
ALLOWED_PUBLICATION_GATEWAY_CALLERS = {
    "src/interfaces/cli/live_session_commands.py",
    "src/interfaces/cli/pipeline_commands.py",
    "src/application/services/daily_publication.py",
    # `aplicar o canal` (spec 007 T18): OrderLedger order + gateway readback/rollback.
    "src/application/services/daily_channel.py",
}


def _imports_remote_client(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module in REMOTE_CLIENT_MODULES:
            return True
        if isinstance(node, ast.Import) and any(
            alias.name in REMOTE_CLIENT_MODULES for alias in node.names
        ):
            return True
    return False


def _has_direct_remote_write(tree: ast.AST) -> bool:
    client_mutators = {
        "upload_video",
        "update_video_metadata",
        "update_video_privacy",
        "set_thumbnail",
        "schedule_video",
        "delete_video",
    }
    collection_mutators = {"insert", "update", "delete", "set"}
    youtube_collections = {
        "videos",
        "thumbnails",
        "playlistItems",
        "playlists",
        "channels",
        "commentThreads",
        "comments",
    }
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr in client_mutators:
            return True
        if node.func.attr not in collection_mutators or not isinstance(node.func.value, ast.Call):
            continue
        collection_call = node.func.value.func
        if (
            isinstance(collection_call, ast.Attribute)
            and collection_call.attr in youtube_collections
        ):
            return True
    return False


def _has_fail_closed_entrypoint(tree: ast.Module) -> bool:
    for node in tree.body:
        if not isinstance(node, ast.If):
            continue
        test = node.test
        is_main_guard = (
            isinstance(test, ast.Compare)
            and isinstance(test.left, ast.Name)
            and test.left.id == "__name__"
            and len(test.comparators) == 1
            and isinstance(test.comparators[0], ast.Constant)
            and test.comparators[0].value == "__main__"
        )
        if is_main_guard and any(
            isinstance(call, ast.Call)
            and isinstance(call.func, ast.Name)
            and call.func.id == "refuse"
            for statement in node.body
            for call in ast.walk(statement)
        ):
            return True
    return False


def test_scripts_with_direct_youtube_clients_fail_closed_before_execution() -> None:
    offenders = []
    for path in (ROOT / "scripts").glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        rel_path = path.relative_to(ROOT).as_posix()
        if rel_path in READ_ONLY_REMOTE_SCRIPTS:
            continue
        if (
            _imports_remote_client(tree) or _has_direct_remote_write(tree)
        ) and not _has_fail_closed_entrypoint(tree):
            offenders.append(rel_path)

    assert not offenders, (
        "Scripts with direct YouTube client access must exit through the shared "
        f"fail-closed handoff before their legacy body can execute: {offenders}"
    )


def test_gateway_write_cli_is_the_only_production_gateway_caller() -> None:
    callers = set()
    for base in (ROOT / "src",):
        for path in base.rglob("*.py"):
            if "tests" in path.parts:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.ImportFrom)
                    and node.module == "src.application.services.publication.publication_gateway"
                    and any(alias.name == "PublicationGateway" for alias in node.names)
                ):
                    callers.add(path.relative_to(ROOT).as_posix())

    unexpected = sorted(callers - ALLOWED_PUBLICATION_GATEWAY_CALLERS)
    assert not unexpected, f"Unexpected production PublicationGateway callers: {unexpected}"


def test_legacy_script_entrypoints_do_not_invoke_their_write_body() -> None:
    offenders = []
    for path in (ROOT / "scripts").glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        rel_path = path.relative_to(ROOT).as_posix()
        if rel_path in READ_ONLY_REMOTE_SCRIPTS:
            continue
        if not (_imports_remote_client(tree) or _has_direct_remote_write(tree)):
            continue
        for node in tree.body:
            if not isinstance(node, ast.If) or not _is_main_guard(node.test):
                continue
            if any(
                isinstance(call, ast.Call)
                and isinstance(call.func, ast.Name)
                and call.func.id == "main"
                for statement in node.body
                for call in ast.walk(statement)
            ):
                offenders.append(path.relative_to(ROOT).as_posix())
                break

    assert not offenders, f"Legacy script __main__ blocks still invoke write bodies: {offenders}"


def _is_main_guard(test: ast.expr) -> bool:
    return (
        isinstance(test, ast.Compare)
        and isinstance(test.left, ast.Name)
        and test.left.id == "__name__"
        and len(test.comparators) == 1
        and isinstance(test.comparators[0], ast.Constant)
        and test.comparators[0].value == "__main__"
    )
