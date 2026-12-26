"""Local contracts for legacy publication; never evidence of a remote write.

Run under unittest without pytest or production auth. Credit guard needs the
normal application dependencies, and is not silently skipped if unavailable.
"""

import ast
import asyncio
import hashlib
import json
import os
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from src.application.services.evidence_aggregator import (
    CollectedEvidenceProviders,
    EvidenceAggregator,
)
from src.application.services.publication.legacy_release_readback import (
    LegacyReadbackError,
    approved_thumbnail_snapshot,
    canonical_release_visibility,
    known_resume_video_id,
    require_approved_artifact_path,
    require_bound_release_visibility,
    require_current_release_readback,
    require_legacy_owner_scope,
    require_private_staging_readback,
)
from src.application.services.publication.publication_gateway import (
    PublicationGatewayError,
    _readback_field_matches,
    _thumbnail_urls_match,
)
from src.domain.entities.evidence import EvidenceSource, EvidenceStatus, OptimizationLevel
from src.domain.value_objects.publication_intent import (
    InvalidPublicationReceiptError,
    PublicationReceipt,
    require_verified_publication_result,
)


class TestLocalPublicationPolicy(unittest.TestCase):
    def test_upload_refuses_failed_timeout_and_missing_readback(self):
        for status, matches, message in (
            ("failed", False, "Upload processing failed or unconfirmed"),
            ("pending", True, "Upload processing pending or poll timed out"),
            ("succeeded", False, "Upload readback failed"),
            (None, True, "Upload processing failed or unconfirmed"),
            ("succeeded", 1, "Upload readback failed"),
        ):
            with (
                self.subTest(status=status, matches=matches),
                self.assertRaisesRegex(InvalidPublicationReceiptError, message),
            ):
                require_verified_publication_result(
                    operation="Upload", processing_status=status, readback_matches=matches
                )

    def test_actual_receipt_value_object_does_not_lose_identity_when_rejected(self):
        # A local value-object test only, not a remote receipt/attestation.
        source_hash = hashlib.sha256(b"local contract input").hexdigest()
        receipt = PublicationReceipt(
            idempotency_key="local-test",
            remote_video_id="abcdefghijk",
            applied_at_utc=datetime.now(UTC),
            sent_hashes=(source_hash,),
            processing_status="pending",
            readback_matches=True,
        )
        with self.assertRaisesRegex(InvalidPublicationReceiptError, "pending or poll timed out"):
            require_verified_publication_result(
                operation="Upload",
                processing_status=receipt.processing_status,
                readback_matches=receipt.readback_matches,
            )
        self.assertEqual(receipt.remote_video_id, "abcdefghijk")
        self.assertEqual(receipt.sent_hashes, (source_hash,))
        self.assertEqual(receipt.processing_status, "pending")

    def test_every_post_upload_intent_requires_status_and_readback(self):
        for stage in (
            "Metadata",
            "Thumbnail",
            "Scheduled publishAt",
            "Privacy",
            "Playlist membership",
        ):
            with self.subTest(stage=stage):
                with self.assertRaisesRegex(
                    InvalidPublicationReceiptError, f"{stage} readback failed"
                ):
                    require_verified_publication_result(
                        operation=stage, processing_status="failed", readback_matches=False
                    )
                with self.assertRaisesRegex(
                    InvalidPublicationReceiptError, f"{stage} processing not confirmed"
                ):
                    require_verified_publication_result(
                        operation=stage, processing_status="pending", readback_matches=True
                    )
                require_verified_publication_result(
                    operation=stage, processing_status="succeeded", readback_matches=True
                )
        require_verified_publication_result(
            operation="Upload", processing_status="succeeded", readback_matches=True
        )

    def test_metadata_and_rollback_snapshot_comparison_rejects_changed_fields(self):
        self.assertTrue(_readback_field_matches("reviewed description ", "reviewed description"))
        self.assertTrue(_readback_field_matches(["a", "b"], ["b", "a"]))
        self.assertFalse(_readback_field_matches("different description", "reviewed description"))
        self.assertFalse(_readback_field_matches(["a", "changed"], ["a", "b"]))
        self.assertFalse(_readback_field_matches("public", "private"))
        self.assertTrue(_readback_field_matches("private", "private"))

    def test_thumbnail_url_comparison_is_not_image_attestation(self):
        path = "https://i.ytimg.com/vi/abcdefghijk/default.jpg"
        self.assertTrue(_thumbnail_urls_match({path}, {path + "?v=cache"}))
        self.assertFalse(_thumbnail_urls_match({path}, {path.replace("default", "other")}))
        self.assertFalse(_thumbnail_urls_match(set(), {path}))
        # Even a matching CDN URL cannot bypass a failed actual readback.
        with self.assertRaisesRegex(InvalidPublicationReceiptError, "Thumbnail readback failed"):
            require_verified_publication_result(
                operation="Thumbnail", processing_status="succeeded", readback_matches=False
            )

    def test_legacy_entrypoint_persists_attempt_and_gates_every_stage_before_finalization(self):
        # Architecture check, not a remote transaction simulation.
        root = Path(__file__).resolve().parents[2]
        tree = ast.parse((root / "src/interfaces/cli/pipeline_commands.py").read_text())
        publish = next(
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef) and node.name == "_publish_run_via_gateway"
        )
        calls = sorted(
            (node for node in ast.walk(publish) if isinstance(node, ast.Call)),
            key=lambda node: node.lineno,
        )

        def attr_calls(owner, name):
            return [
                node
                for node in calls
                if isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == owner
                and node.func.attr == name
            ]

        apply_calls = attr_calls("gateway", "apply")
        gates = [
            node
            for node in calls
            if isinstance(node.func, ast.Name)
            and node.func.id == "require_verified_publication_result"
        ]
        self.assertEqual(len(apply_calls), 6)
        self.assertEqual(len(gates), 6)
        for apply, gate in zip(apply_calls, gates, strict=True):
            self.assertLess(apply.lineno, gate.lineno)
        for gate, subsequent_apply in zip(gates[:-1], apply_calls[1:], strict=True):
            self.assertLess(gate.lineno, subsequent_apply.lineno)
        self.assertLess(gates[-1].lineno, attr_calls("ledger", "finalize")[0].lineno)

        put_calls = [
            node
            for node in attr_calls("store", "put")
            if node.args
            and isinstance(node.args[0], ast.Constant)
            and node.args[0].value in {"youtube_video_id", "publication_receipt"}
        ]
        self.assertEqual(len(put_calls), 2)
        self.assertTrue(
            all(apply_calls[0].lineno < node.lineno < gates[0].lineno for node in put_calls)
        )
        gateway = next(
            node
            for node in calls
            if isinstance(node.func, ast.Name) and node.func.id == "PublicationGateway"
        )
        thumbnail_guard = next(
            kw.value for kw in gateway.keywords if kw.arg == "require_thumbnail_content"
        )
        self.assertIsInstance(thumbnail_guard, ast.Constant)
        self.assertIs(thumbnail_guard.value, True)
        content_readback_calls = attr_calls("api", "verify_thumbnail")
        self.assertEqual(len(content_readback_calls), 1)
        verify_calls = [
            node
            for node in calls
            if isinstance(node.func, ast.Name) and node.func.id == "verify_current_release"
        ]
        self.assertEqual(len(verify_calls), 3)
        # Playlist is staged and verified before the first visibility intent.
        self.assertLess(apply_calls[3].lineno, verify_calls[0].lineno)
        self.assertLess(verify_calls[0].lineno, apply_calls[4].lineno)
        self.assertLess(gates[4].lineno, verify_calls[1].lineno)
        self.assertLess(gates[5].lineno, verify_calls[2].lineno)
        self.assertLess(verify_calls[2].lineno, attr_calls("ledger", "finalize")[0].lineno)
        staging_calls = [
            node
            for node in calls
            if isinstance(node.func, ast.Name) and node.func.id == "verify_private_staging"
        ]
        self.assertEqual(len(staging_calls), 2)
        self.assertLess(staging_calls[0].lineno, apply_calls[0].lineno)
        self.assertLess(staging_calls[1].lineno, apply_calls[1].lineno)
        scope = next(
            node
            for node in calls
            if isinstance(node.func, ast.Name) and node.func.id == "require_legacy_owner_scope"
        )
        self.assertLess(scope.lineno, apply_calls[0].lineno)
        oauth = next(
            node
            for node in calls
            if isinstance(node.func, ast.Attribute)
            and node.func.attr == "get_authenticated_service"
        )
        self.assertLess(scope.lineno, oauth.lineno)
        bound_checks = [
            node
            for node in calls
            if isinstance(node.func, ast.Name) and node.func.id == "verify_approval_bound_artifacts"
        ]
        snapshot = next(
            node
            for node in calls
            if isinstance(node.func, ast.Name) and node.func.id == "approved_thumbnail_snapshot"
        )
        cdn_readback = content_readback_calls[0]
        self.assertLess(snapshot.lineno, cdn_readback.lineno)
        self.assertTrue(any(node.lineno < snapshot.lineno for node in bound_checks))
        self.assertTrue(
            any(cdn_readback.lineno < node.lineno < verify_calls[0].lineno for node in bound_checks)
        )
        self.assertTrue(
            any(
                verify_calls[0].lineno < node.lineno < apply_calls[4].lineno
                for node in bound_checks
            )
        )
        self.assertTrue(
            any(
                verify_calls[1].lineno < node.lineno < apply_calls[5].lineno
                for node in bound_checks
            )
        )
        self.assertTrue(
            any(
                verify_calls[2].lineno < node.lineno < attr_calls("ledger", "finalize")[0].lineno
                for node in bound_checks
            )
        )
        # No additional direct mutating API calls introduced by reconciliation.
        for operation in ("set_privacy", "schedule_publish", "update_metadata", "add_to_playlist"):
            self.assertEqual(attr_calls("api", operation), [])

    def test_unverified_privacy_rollback_is_failure_not_success(self):
        # Deliberately unsuccessful LOCAL receipt value, not an observation
        # of YouTube and not a simulated remote API.
        receipt = PublicationReceipt(
            idempotency_key="local-privacy-refusal",
            remote_video_id="abcdefghijk",
            applied_at_utc=datetime.now(UTC),
            sent_hashes=(hashlib.sha256(b"local review").hexdigest(),),
            processing_status="failed",
            readback_matches=False,
        )
        with self.assertRaisesRegex(InvalidPublicationReceiptError, "Privacy readback failed"):
            require_verified_publication_result(
                operation="Privacy",
                processing_status=receipt.processing_status,
                readback_matches=receipt.readback_matches,
            )

        # Architecture evidence only: verify the actual production rollback
        # branch re-reads privacy and raises if restoration was not verified;
        # an exception is persisted as PUBLISH FAILED, not a finalized order.
        root = Path(__file__).resolve().parents[2]
        gateway = ast.parse(
            (root / "src/application/services/publication/publication_gateway.py").read_text()
        )
        privacy = next(
            node
            for node in ast.walk(gateway)
            if isinstance(node, ast.FunctionDef) and node.name == "_apply_set_privacy"
        )
        calls = sorted(
            (node for node in ast.walk(privacy) if isinstance(node, ast.Call)),
            key=lambda node: node.lineno,
        )
        writes = [
            call
            for call in calls
            if isinstance(call.func, ast.Attribute) and call.func.attr == "set_privacy"
        ]
        reads = [
            call
            for call in calls
            if isinstance(call.func, ast.Attribute) and call.func.attr == "get_video"
        ]
        self.assertEqual(len(writes), 2)
        self.assertEqual(len(reads), 3)
        self.assertLess(writes[1].lineno, reads[2].lineno)
        raises = [
            node
            for node in ast.walk(privacy)
            if isinstance(node, ast.Raise)
            and node.exc is not None
            and "snapshot rollback could not be verified" in ast.unparse(node.exc)
        ]
        self.assertEqual(len(raises), 1)
        self.assertIsInstance(raises[0].exc, ast.Call)
        self.assertEqual(ast.unparse(raises[0].exc.func), "PublicationGatewayError")
        self.assertTrue(issubclass(PublicationGatewayError, RuntimeError))
        self.assertLess(reads[2].lineno, raises[0].lineno)
        self.assertTrue(
            any(
                isinstance(node, ast.If)
                and "rollback.get('privacy_status') != prior_privacy" in ast.unparse(node.test)
                and raises[0] in list(ast.walk(node))
                for node in ast.walk(privacy)
            )
        )
        pipeline = ast.parse((root / "src/interfaces/cli/pipeline_commands.py").read_text())
        publish = next(
            node
            for node in pipeline.body
            if isinstance(node, ast.FunctionDef) and node.name == "_publish_run_via_gateway"
        )
        failures = [
            node
            for node in ast.walk(publish)
            if isinstance(node, ast.ExceptHandler)
            and "store.mark('PUBLISH', 'FAILED'" in ast.unparse(node)
        ]
        self.assertEqual(len(failures), 1)
        self.assertIn("RuntimeError", ast.unparse(failures[0].type))
        self.assertNotIn("ledger.finalize", ast.unparse(failures[0]))
        self.assertTrue(any(isinstance(node, ast.Raise) for node in ast.walk(failures[0])))

    def test_unavailable_vidiq_preserves_degradation_reason_without_evidence_fabrication(self):
        # No provider configured: real aggregation with honest absence.
        bundle = asyncio.run(
            EvidenceAggregator(CollectedEvidenceProviders()).aggregate(
                "local-contract", requested_level=OptimizationLevel.MAX
            )
        )
        record = bundle.by_source(EvidenceSource.VIDIQ_VIDEO_WATCH)
        self.assertIsNotNone(record)
        self.assertEqual(record.status, EvidenceStatus.UNAVAILABLE)
        self.assertEqual(record.payload, {})
        self.assertIsNone(record.cost)
        self.assertEqual(bundle.effective_level, OptimizationLevel.RECOVERY)
        self.assertEqual(bundle.degradation_reason, "VIDIQ_UNAVAILABLE_OR_INSUFFICIENT")


class TestLocalCurrentReleaseReadback(unittest.TestCase):
    def _readback(self, **overrides):
        # Explicit local shape inputs only, not observations of a real video.
        values = {
            "channel_id": "reviewed-channel",
            "source_sha256": "reviewed-render-hash",
            "privacy_status": "private",
            "scheduled_publish_at_utc": None,
            "metadata": {"title": "Reviewed", "description": "Description ", "tags": ["b", "a"]},
        }
        values.update(overrides)
        return values

    def _require_current(self, remote, **overrides):
        expected = {
            "channel_id": "reviewed-channel",
            "source_hash": "reviewed-render-hash",
            "metadata": {"title": "Reviewed", "description": "Description", "tags": ["a", "b"]},
            "expected_privacy": "private",
            "expected_schedule": None,
            "processing_status": "succeeded",
            "thumbnail_matches": True,
            "playlist_matches": True,
        }
        expected.update(overrides)
        require_current_release_readback(remote, **expected)

    def test_current_metadata_normalizations_and_unscheduled_private_state(self):
        self._require_current(self._readback())
        self._require_current(self._readback(privacy_status="public"), expected_privacy="public")

    def test_stale_receipts_cannot_substitute_current_verification(self):
        for remote, overrides, reason in (
            (self._readback(metadata={"title": "Changed"}), {}, "current metadata differs"),
            (self._readback(), {"thumbnail_matches": False}, "thumbnail content readback failed"),
            (self._readback(), {"playlist_matches": False}, "playlist membership readback failed"),
            (self._readback(privacy_status="public"), {}, "current privacy differs"),
            (self._readback(), {"processing_status": "pending"}, "processing is failed, pending"),
            (self._readback(channel_id="other"), {}, "different or unknown channel"),
            (self._readback(source_sha256=None), {}, "source hash attestation differs"),
        ):
            with self.subTest(reason=reason), self.assertRaisesRegex(LegacyReadbackError, reason):
                self._require_current(remote, **overrides)

    def test_scheduled_state_requires_exact_timezone_aware_instant(self):
        expected = "2027-01-05T15:00:00Z"
        self._require_current(
            self._readback(scheduled_publish_at_utc="2027-01-05T12:00:00-03:00"),
            expected_schedule=expected,
        )
        for actual in (None, "2027-01-05T15:00:00", "2027-01-05T15:01:00Z", {}):
            with (
                self.subTest(actual=actual),
                self.assertRaisesRegex(LegacyReadbackError, "current publishAt differs"),
            ):
                self._require_current(
                    self._readback(scheduled_publish_at_utc=actual),
                    expected_schedule=expected,
                )
        with self.assertRaisesRegex(LegacyReadbackError, "current publishAt differs"):
            self._require_current(self._readback(scheduled_publish_at_utc=expected))

    def test_existing_visible_scheduled_or_uncertain_resume_requires_manual_reconciliation(self):
        expected = {"channel_id": "reviewed-channel", "source_hash": "reviewed-render-hash"}
        require_private_staging_readback(self._readback(), **expected)
        for remote in (
            self._readback(privacy_status="public"),
            self._readback(privacy_status="unlisted"),
            self._readback(privacy_status=None),
            self._readback(scheduled_publish_at_utc="2027-01-05T15:00:00Z"),
        ):
            with (
                self.subTest(remote=remote),
                self.assertRaisesRegex(
                    LegacyReadbackError,
                    "already visible, scheduled, or its staging visibility is uncertain",
                ),
            ):
                require_private_staging_readback(remote, **expected)

    def test_remembered_upload_requires_consistent_durable_attempt_before_retry(self):
        expected = {
            "remembered_video_id": "abcdefghijk",
            "remembered_order_id": "order-1",
            "order_id": "order-1",
            "channel_id": "reviewed-channel",
            "source_hash": "reviewed-render-hash",
        }
        attempt = {
            "channel_id": "reviewed-channel",
            "source_hashes": ["reviewed-render-hash"],
            "remote_video_id": "abcdefghijk",
            "state": "uploaded",
        }
        self.assertEqual(known_resume_video_id(attempt=attempt, **expected), "abcdefghijk")
        with self.assertRaisesRegex(LegacyReadbackError, "no matching durable attempt"):
            known_resume_video_id(attempt=None, **expected)
        with self.assertRaisesRegex(LegacyReadbackError, "differs from durable attempt"):
            known_resume_video_id(attempt={**attempt, "remote_video_id": "other123456"}, **expected)
        with self.assertRaisesRegex(LegacyReadbackError, "differs from reviewed channel or source"):
            known_resume_video_id(attempt={**attempt, "source_hashes": ["changed"]}, **expected)
        with self.assertRaisesRegex(LegacyReadbackError, "does not belong to this order"):
            known_resume_video_id(attempt=attempt, **{**expected, "remembered_order_id": "other"})
        self.assertIsNone(
            known_resume_video_id(
                attempt=None,
                **{**expected, "remembered_video_id": None, "remembered_order_id": None},
            )
        )


class TestLocalApprovedArtifactsAndScope(unittest.TestCase):
    def test_thumbnail_snapshot_contains_only_reviewed_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            image = Path(directory).resolve() / "reviewed.png"
            original = b"reviewed thumbnail contract bytes"
            image.write_bytes(original)
            approved_hash = hashlib.sha256(original).hexdigest()
            with approved_thumbnail_snapshot(image, image, approved_hash) as snapshot:
                self.assertNotEqual(snapshot, image)
                self.assertEqual(snapshot.read_bytes(), original)
            self.assertFalse(snapshot.exists())

            image.write_bytes(b"changed before verifying")
            with (
                self.assertRaisesRegex(LegacyReadbackError, "approved thumbnail bytes changed"),
                approved_thumbnail_snapshot(image, image, approved_hash),
            ):
                self.fail("changed artifact must never reach the verifier")

            image.write_bytes(original)
            with (
                self.assertRaisesRegex(LegacyReadbackError, "approved thumbnail bytes changed"),
                approved_thumbnail_snapshot(image, image, approved_hash) as snapshot,
            ):
                image.write_bytes(b"changed during verifying")
                self.assertEqual(snapshot.read_bytes(), original)

            image.write_bytes(original)
            with (
                self.assertRaisesRegex(LegacyReadbackError, "approved thumbnail bytes changed"),
                approved_thumbnail_snapshot(image, image, approved_hash) as snapshot,
            ):
                snapshot.write_bytes(b"wrong bytes")
            self.assertEqual(image.read_bytes(), original)

    def test_approved_paths_reject_content_identical_alias_and_symlink(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            image = root / "reviewed.png"
            image.write_bytes(b"same")
            require_approved_artifact_path(image, image)
            other = root / "other.png"
            other.write_bytes(image.read_bytes())
            with self.assertRaisesRegex(LegacyReadbackError, "path changed"):
                require_approved_artifact_path(other, image)
            child = root / "child"
            child.mkdir()
            with self.assertRaisesRegex(LegacyReadbackError, "path changed"):
                require_approved_artifact_path(child / ".." / image.name, image)

            # Linux CI exercises an actual symlink; Windows may prohibit
            # creating one without developer mode. The lexical path-drift
            # checks above still execute on Windows regardless of privilege.
            if os.name != "nt":
                alias = root / "alias.png"
                alias.symlink_to(image)
                with self.assertRaisesRegex(LegacyReadbackError, "path changed"):
                    require_approved_artifact_path(alias, image)
                # Replacing the canonical artifact itself with a symlink
                # fails even when the pointed-to bytes are identical.
                image.unlink()
                image.symlink_to(other)
                with self.assertRaisesRegex(LegacyReadbackError, "path changed"):
                    require_approved_artifact_path(image, image)

    def test_private_scheduled_release_requires_schedule_scope_before_any_write(self):
        base = {"publish", "metadata", "thumbnail"}
        with self.assertRaisesRegex(LegacyReadbackError, "schedule"):
            require_legacy_owner_scope(
                base, privacy="private", publish_at="2027-01-05T15:00:00Z", playlist_id=None
            )
        require_legacy_owner_scope(
            base | {"schedule"},
            privacy="private",
            publish_at="2027-01-05T15:00:00Z",
            playlist_id=None,
        )
        # A scheduled public release needs schedule, not set_privacy.
        require_legacy_owner_scope(
            base | {"schedule"},
            privacy="public",
            publish_at="2027-01-05T15:00:00Z",
            playlist_id=None,
        )
        with self.assertRaisesRegex(LegacyReadbackError, "set_privacy"):
            require_legacy_owner_scope(base, privacy="public", publish_at=None, playlist_id=None)
        with self.assertRaisesRegex(LegacyReadbackError, "add_to_playlist"):
            require_legacy_owner_scope(
                base | {"schedule"},
                privacy="private",
                publish_at="2027-01-05T15:00:00Z",
                playlist_id="approved-playlist",
            )
        require_legacy_owner_scope(
            base | {"schedule", "add_to_playlist"},
            privacy="private",
            publish_at="2027-01-05T15:00:00Z",
            playlist_id="approved-playlist",
        )


class TestLocalReleaseVisibilityBinding(unittest.TestCase):
    def test_real_release_manifest_can_change_visibility_without_changing_artifact_hashes(self):
        from src.application.workflow.release import ReleaseBuilder
        from src.application.workflow.universal_contracts import ReleaseManifest

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            artifacts = {}
            for name in ("video", "metadata", "thumbnail", "timeline", "evidence"):
                path = root / name
                path.write_bytes(name.encode())
                artifacts[name] = str(path)
            builder = ReleaseBuilder("reviewed-spec")
            original = builder.build("reviewed-release", artifacts, privacy_status="private")
            manifest_path = root / "release.json"
            approved = {"final_privacy": "private", "publish_at": None}
            manifest_path.write_text(original.model_dump_json())
            self.assertEqual(
                require_bound_release_visibility(approved, json.loads(manifest_path.read_text())),
                ("private", None),
            )
            for change in (
                {"privacy_status": "public"},
                {"publish_at": "2027-01-05T15:00:00Z"},
                {"privacy_status": "unlisted", "publish_at": "2027-01-05T15:00:00Z"},
            ):
                with self.subTest(change=change):
                    manifest_path.write_text(original.model_copy(update=change).model_dump_json())
                    modified = ReleaseManifest.model_validate_json(manifest_path.read_text())
                    # Existing artifact verification alone accepts this change.
                    self.assertTrue(builder.verify(modified, artifacts))
                    self.assertEqual(modified.video_hash, original.video_hash)
                    self.assertEqual(modified.thumbnail_hash, original.thumbnail_hash)
                    self.assertEqual(modified.metadata_hash, original.metadata_hash)
                    with self.assertRaisesRegex(
                        LegacyReadbackError, "differs from reviewed approval"
                    ):
                        require_bound_release_visibility(
                            approved, json.loads(manifest_path.read_text())
                        )

    def test_schedule_normalization_and_missing_fields_fail_closed(self):
        approved = {"final_privacy": "PRIVATE", "publish_at": "2027-01-05T12:00:00-03:00"}
        self.assertEqual(
            require_bound_release_visibility(
                approved, {"privacy_status": "private", "publish_at": "2027-01-05T15:00:00Z"}
            ),
            ("private", "2027-01-05T15:00:00+00:00"),
        )
        for modified in (
            {"privacy_status": "private", "publish_at": None},
            {"privacy_status": "private", "publish_at": "2027-01-05T15:00:01Z"},
        ):
            with self.assertRaisesRegex(LegacyReadbackError, "differs from reviewed approval"):
                require_bound_release_visibility(approved, modified)
        with self.assertRaisesRegex(LegacyReadbackError, "prepare and review again"):
            require_bound_release_visibility(
                {"final_privacy": "private"}, {"privacy_status": "private", "publish_at": None}
            )
        with self.assertRaisesRegex(LegacyReadbackError, "prepare and review again"):
            require_bound_release_visibility(approved, {"privacy_status": "private"})
        for invalid in ("", "2027-01-05T15:00:00", 1):
            with self.assertRaisesRegex(LegacyReadbackError, "timezone-aware"):
                canonical_release_visibility("private", invalid)


class TestLocalVidIQCreditPolicy(unittest.TestCase):
    def test_insufficient_credits_refused_without_network_or_debit(self):
        from src.infrastructure.vidiq.credit_guard import (
            CreditBudgetGuard,
            CreditPolicy,
            InsufficientCreditsError,
        )
        from src.infrastructure.vidiq.credit_ledger import CreditLedger

        with tempfile.TemporaryDirectory() as directory:
            ledger = CreditLedger(path=Path(directory) / "credits.json", monthly_cap=5, daily_cap=2)
            guard = CreditBudgetGuard(
                CreditPolicy(allow_credit_usage=True, min_credit_reserve=1),
                balance=1,
                persistent_ledger=ledger,
            )
            with self.assertRaisesRegex(
                InsufficientCreditsError, "VIDIQ_MIN_CREDIT_RESERVE"
            ) as failure:
                guard.authorize("keyword_research", 1)
            self.assertEqual(failure.exception.blocker, "VIDIQ_CREDITS_INSUFFICIENT")
            self.assertEqual(guard.spent, 0)
            self.assertEqual(guard.ledger, [])
            self.assertEqual(ledger.remaining_today(), 2)
            self.assertIsNone(ledger.known_cost("keyword_research"))
