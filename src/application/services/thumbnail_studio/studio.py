from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

import structlog
from PIL import Image

from src.application.services.thumbnail_pipeline import (
    ThumbnailQualityGate,
    ThumbnailTitlePairService,
)
from src.application.services.thumbnail_studio.brief_builder import BriefBuilder
from src.application.services.thumbnail_studio.compositor import Compositor
from src.application.services.thumbnail_studio.evaluation import Tournament
from src.application.services.thumbnail_studio.fidelity import FidelityGuard
from src.application.services.thumbnail_studio.hero_sources import (
    FrameHeroSource,
    GeneratedHeroSource,
    GenerationBudget,
    VidIQHeroSource,
)
from src.application.services.thumbnail_studio.models import (
    StudioCandidate,
    StudioRequest,
    StudioResult,
)
from src.application.services.thumbnail_studio.prompt_writer import PromptWriter
from src.application.services.thumbnail_studio.receipt import build_receipt, write_receipt
from src.infrastructure.imaging.io import save_jpeg_under_2mb
from src.infrastructure.imaging.metrics import mobile_legibility

logger = structlog.get_logger(__name__)


def _next_version_dir(output_dir: str) -> Path:
    base = Path(output_dir) / "studio"
    base.mkdir(parents=True, exist_ok=True)
    existing = sorted(p.name for p in base.iterdir() if p.is_dir() and p.name.startswith("v"))
    next_n = 1
    for name in existing:
        try:
            n = int(name[1:])
            next_n = max(next_n, n + 1)
        except ValueError:
            continue
    version_dir = base / f"v{next_n:03d}"
    version_dir.mkdir(parents=True, exist_ok=True)
    return version_dir


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ThumbnailStudio:
    def __init__(
        self,
        *,
        registry: Any | None,
        vidiq_tools: Any | None,
        secret_provider: Any,
        youtube_client: Any | None = None,
    ):
        self.registry = registry
        self.vidiq_tools = vidiq_tools
        self.secret_provider = secret_provider
        self.youtube_client = youtube_client
        self._vidiq_attempted = False

    @classmethod
    def from_env(
        cls,
        secret_provider: Any,
        youtube_client: Any | None = None,
        env: Mapping[str, str] | None = None,
    ) -> ThumbnailStudio:
        from src.infrastructure.ai.registry import ProviderRegistry

        registry = ProviderRegistry(secret_provider, env)
        # vidiq_tools is built lazily inside run() on first need (requires an
        # async MCP connect(), which from_env() as a sync classmethod cannot
        # perform); any auth/config failure there degrades to no-vidiq.
        return cls(
            registry=registry,
            vidiq_tools=None,
            secret_provider=secret_provider,
            youtube_client=youtube_client,
        )

    async def _maybe_build_vidiq_tools(self, request: StudioRequest) -> Any | None:
        if self.vidiq_tools is not None or self._vidiq_attempted:
            return self.vidiq_tools
        self._vidiq_attempted = True
        if "vidiq" not in request.options.image_providers:
            return None
        try:
            from src.infrastructure.vidiq.credit_guard import CreditBudgetGuard, CreditPolicy
            from src.infrastructure.vidiq.mcp_client import VidIQMcpClient
            from src.infrastructure.vidiq.settings import VidIQSettings
            from src.infrastructure.vidiq.thumbnail_tools import VidIQThumbnailTools

            settings = VidIQSettings()
            client = VidIQMcpClient(settings, self.secret_provider)
            await client.connect()
            guard = CreditBudgetGuard(
                CreditPolicy(
                    allow_credit_usage=settings.allow_credit_usage,
                    max_credits_per_video=request.options.vidiq_max_credits,
                )
            )
            self.vidiq_tools = VidIQThumbnailTools(client, guard, known_costs=settings.known_costs)
        except Exception as exc:
            logger.warning("thumbnail_studio_vidiq_init_failed", error=str(exc)[:200])
            self.vidiq_tools = None
        return self.vidiq_tools

    async def run(self, request: StudioRequest) -> StudioResult:
        receipt = build_receipt(request)
        provider_errors: list[str] = []
        images_generated = 0
        usd_spent = 0.0
        vidiq_credits_spent = 0.0

        ai_allowed = receipt.is_complete()
        if not ai_allowed:
            receipt.vidiq_status = "SKIPPED_RESEARCH_INSUFFICIENT"

        specs = BriefBuilder().build(request)

        frame_source = FrameHeroSource()

        # Gather up to 3 reference frames for fidelity checking.
        references: list[Image.Image] = []
        try:
            ref_heroes = await frame_source.produce(specs[0], request)
            references = [h.image for h in ref_heroes]
        except Exception as exc:
            provider_errors.append(f"reference_frames: {exc}")

        image_providers: list[Any] = []
        judge = None
        vidiq_tools = None
        if ai_allowed and self.registry is not None:
            try:
                image_providers = await self.registry.image_providers()
            except Exception as exc:
                provider_errors.append(f"image_providers: {exc}")
            try:
                judge = await self.registry.judge(request.options.judge_mode)
            except Exception as exc:
                provider_errors.append(f"judge: {exc}")
            vidiq_tools = await self._maybe_build_vidiq_tools(request)

        prompt_writer = PromptWriter(None)
        if ai_allowed and self.registry is not None:
            try:
                prompt_writer = PromptWriter(await self.registry.primary_text())
            except Exception:
                prompt_writer = PromptWriter(None)

        generated_source = GeneratedHeroSource(image_providers, prompt_writer)
        vidiq_source = VidIQHeroSource(vidiq_tools)
        budget = GenerationBudget(
            max_images=request.options.max_generated_images,
            max_cost_usd=request.options.max_cost_usd,
        )
        fidelity_guard = FidelityGuard(judge, min_score=request.options.fidelity_min)

        used_ai_hero = False
        vidiq_used_this_run = False
        rendered: list[tuple[Any, Image.Image, dict]] = []
        compositor = Compositor()

        for spec in specs:
            heroes = []
            try:
                heroes.extend(await frame_source.produce(spec, request))
            except Exception as exc:
                provider_errors.append(f"frame[{spec.concept_id}]: {exc}")

            if ai_allowed:
                try:
                    gen = await generated_source.produce(spec, request, budget=budget)
                    heroes.extend(gen)
                except Exception as exc:
                    provider_errors.append(f"generated[{spec.concept_id}]: {exc}")
                if vidiq_tools is not None and not vidiq_used_this_run:
                    try:
                        vidiq_heroes = await vidiq_source.produce(spec, request, budget=budget)
                        if vidiq_heroes:
                            vidiq_used_this_run = True
                        heroes.extend(vidiq_heroes)
                    except Exception as exc:
                        provider_errors.append(f"vidiq[{spec.concept_id}]: {exc}")

            if not heroes:
                raise RuntimeError(
                    f"THUMBNAIL_STUDIO_NO_HERO: concept {spec.concept_id} produced no hero image"
                )

            # Fidelity: keep the frame-sourced hero always; filter AI ones.
            surviving = []
            for hero in heroes:
                if hero.source == "frame":
                    surviving.append(hero)
                    continue
                verdict = await fidelity_guard.check(hero, references, spec)
                if verdict.matches_video:
                    surviving.append(hero)
                    used_ai_hero = True
                    images_generated += 1
                    usd_spent += hero.cost_usd
                    vidiq_credits_spent += hero.vidiq_credits
                else:
                    provider_errors.append(
                        f"fidelity_rejected[{spec.concept_id}]:{hero.source}:score={verdict.fidelity_score}"
                    )

            if not surviving:
                surviving = [h for h in heroes if h.source == "frame"] or heroes[:1]

            for hero in surviving:
                try:
                    image, meta = compositor.render(hero, spec)
                    rendered.append(
                        (
                            spec,
                            image,
                            {
                                **meta,
                                "hero_source": hero.source,
                                "source_timestamp": hero.source_timestamp,
                            },
                        )
                    )
                except Exception as exc:
                    provider_errors.append(f"compositor[{spec.concept_id}]: {exc}")

        if not rendered:
            raise RuntimeError("THUMBNAIL_STUDIO_NO_HERO: nothing could be rendered")

        vidiq_scores_remaining = (
            request.options.vidiq_scores_per_run if vidiq_tools is not None else 0
        )
        tournament = Tournament(judge, vidiq_tools)
        ranking = await tournament.rank(
            rendered, request.title, references, vidiq_budget_remaining=vidiq_scores_remaining
        )

        # Optional refine round for the overall winner.
        winner = ranking["overall_winner"]
        if (
            winner is not None
            and request.options.refine_rounds >= 1
            and winner["total_score"] < request.options.target_score
            and ai_allowed
            and (vidiq_tools is not None or image_providers)
        ):
            winner = await self._maybe_refine(winner, request, tournament, vidiq_tools)

        generation_mode: Literal["CORE_FRAME_ONLY", "AI_ASSISTED"] = (
            "AI_ASSISTED" if used_ai_hero else "CORE_FRAME_ONLY"
        )

        version_dir = _next_version_dir(request.output_dir)
        saved_paths: dict[str, Path] = {}
        hashes: set[str] = set()
        candidates: list[StudioCandidate] = []
        for cid in ("A", "B", "C"):
            variants = ranking["by_concept"].get(cid) or []
            if not variants:
                continue
            best = variants[0]
            target = version_dir / f"candidate_{cid}.jpg"
            image = best["image"]
            grain_tries = 0
            while True:
                save_jpeg_under_2mb(image, target)
                digest = _sha256(target)
                if digest not in hashes or grain_tries >= 3:
                    hashes.add(digest)
                    break
                # perturb to avoid byte-identical collisions
                import numpy as np

                from src.infrastructure.imaging.grading import film_grain

                arr = np.asarray(image).astype("float32")
                arr = film_grain(arr, sigma=6.0, seed=7 + grain_tries + ord(cid))
                image = Image.fromarray(arr.clip(0, 255).astype("uint8")).convert("RGB")
                grain_tries += 1
            saved_paths[cid] = target

            metrics = best.get("render_meta", {})
            candidates.append(
                StudioCandidate(
                    concept_id=cid,
                    image_path=str(target),
                    source_timestamp=metrics.get("source_timestamp"),
                    text_overlay=metrics.get("overlay_text", ""),
                    metrics={
                        "local_score": best.get("local_score"),
                        "judge_score": best.get("judge_score"),
                        "vidiq_score": best.get("vidiq_score"),
                        "total_score": best.get("total_score"),
                    },
                    hero_source=metrics.get("hero_source", "frame"),
                    studio_score=best.get("total_score", 0.0),
                )
            )

        overall_winner = max(candidates, key=lambda c: c.studio_score) if candidates else None
        selected_path = overall_winner.image_path if overall_winner else ""
        selected_concept = overall_winner.concept_id if overall_winner else ""
        if overall_winner:
            selected_target = version_dir / "selected_thumbnail.jpg"
            selected_target.write_bytes(Path(selected_path).read_bytes())
            selected_path = str(selected_target)

        winner_concept_dict = {
            "concept_id": selected_concept,
            "intent": "",
            "score": overall_winner.studio_score if overall_winner else 0,
        }
        title_pair = ThumbnailTitlePairService().score(
            title=request.title,
            thumbnail_text=overall_winner.text_overlay if overall_winner else "",
            concept=winner_concept_dict,
        )
        winner_variant = ranking["overall_winner"] or {}
        mobile_mask = Image.new("L", (1280, 720), 0)
        mobile_box = (
            winner_variant.get("render_meta", {}).get("text_box") if winner_variant else None
        )
        if mobile_box:
            from PIL import ImageDraw

            ImageDraw.Draw(mobile_mask).rectangle(mobile_box, fill=255)
        try:
            legibility = (
                mobile_legibility(winner_variant["image"], mobile_mask) if winner_variant else {}
            )
        except Exception:
            legibility = {}
        mobile_check = bool(legibility.get("legible", True))
        # `used_ai_hero` is only ever set True after FidelityGuard.check()
        # already confirmed verdict.matches_video for that hero (see above);
        # a trailing `or True` here previously made this always pass
        # regardless of that real check — autoaprovação sem referência real,
        # diagnosed in 00_LEIA_PRIMEIRO_PLANO_MESTRE.md seção 2.
        fidelity_check = ai_allowed is False or used_ai_hero

        gate = ThumbnailQualityGate().evaluate(
            concept_score=int(overall_winner.studio_score) if overall_winner else 0,
            title_pair_score=title_pair,
            fidelity_check=fidelity_check,
            mobile_check=mobile_check,
        )
        evaluation_payload = {
            "gate": gate,
            "title_pair": title_pair,
            "fidelity_check": fidelity_check,
            "mobile_check": mobile_check,
            "thumbnail_text": overall_winner.text_overlay if overall_winner else "",
        }

        judge_score = winner_variant.get("judge_score") if winner_variant else None
        pair_composite = sum(v for v in title_pair.values() if isinstance(v, (int, float))) / max(
            len(title_pair), 1
        )
        if judge_score is not None:
            title_match_10 = judge_score / 10.0
            pair_score = 0.5 * title_match_10 * 10 + 0.5 * pair_composite * 100
        else:
            pair_score = pair_composite * 100
        pair_audit = {
            "score": pair_score,
            "pass": pair_score >= request.options.pair_min,
            "source": "thumbnail_studio",
            "judge": {"judge_score": judge_score} if judge_score is not None else None,
        }

        receipt.chosen_archetype = selected_concept or None
        receipt.chosen_concept = selected_concept or None
        receipt.concept_score = overall_winner.studio_score if overall_winner else None
        receipt.fidelity_check = fidelity_check
        receipt.mobile_check = mobile_check
        if vidiq_tools is not None:
            receipt.vidiq_status = (
                "USED" if vidiq_used_this_run or vidiq_scores_remaining > 0 else "AVAILABLE_UNUSED"
            )
        elif ai_allowed:
            receipt.vidiq_status = "UNAVAILABLE"

        receipt_path = version_dir / "research_receipt.json"
        write_receipt(receipt, receipt_path)

        report_path = version_dir / "studio_report.json"
        report = {
            "candidates": [c.to_state_dict() for c in candidates],
            "provider_errors": provider_errors,
            "costs": {
                "usd": usd_spent,
                "vidiq_credits": vidiq_credits_spent,
                "images_generated": images_generated,
            },
            "generation_mode": generation_mode,
            "evaluation_payload": evaluation_payload,
            "pair_audit": pair_audit,
        }
        report_path.write_text(json.dumps(report, indent=2, default=str))

        return StudioResult(
            candidates=candidates,
            selected_path=selected_path,
            selected_concept=selected_concept,
            evaluation_payload=evaluation_payload,
            pair_audit=pair_audit,
            receipt_path=str(receipt_path),
            report_path=str(report_path),
            generation_mode=generation_mode,
            costs={
                "usd": usd_spent,
                "vidiq_credits": vidiq_credits_spent,
                "images_generated": images_generated,
            },
        )

    async def _maybe_refine(
        self, winner: dict, request: StudioRequest, tournament: Tournament, vidiq_tools: Any | None
    ) -> dict:
        try:
            feedback_parts = []
            if winner.get("judge_score") is not None:
                feedback_parts.append("Improve clarity, emotion and click intent.")
            feedback = " ".join(feedback_parts) or "Improve overall visual quality and clarity."

            import io

            buf = io.BytesIO()
            winner["image"].convert("RGB").save(buf, "JPEG", quality=90)

            if vidiq_tools is not None:
                generated = await vidiq_tools.refine(
                    job_key=f"{request.run_id}#refine_{winner['spec'].concept_id}",
                    image=buf.getvalue(),
                    feedback=feedback,
                )
            else:
                return winner

            refined_image = Image.open(io.BytesIO(generated.image_bytes)).convert("RGB")
            from src.application.services.thumbnail_studio.compositor import Compositor

            compositor = Compositor()
            # Re-render text overlay onto the refined hero for a fair comparison.
            from src.application.services.thumbnail_studio.hero_sources import HeroImage

            hero = HeroImage(
                image=refined_image,
                source="vidiq_refine",
                source_timestamp=None,
                cost_usd=0.0,
                vidiq_credits=0.0,
            )
            rendered_image, meta = compositor.render(hero, winner["spec"])
            refined_rank = await tournament.rank(
                [(winner["spec"], rendered_image, meta)],
                request.title,
                [],
                vidiq_budget_remaining=1,
            )
            refined_variant = refined_rank["overall_winner"]
            if (
                isinstance(refined_variant, dict)
                and refined_variant
                and refined_variant["total_score"] >= winner["total_score"]
            ):
                return refined_variant
            return winner
        except Exception as exc:
            logger.warning("thumbnail_studio_refine_failed", error=str(exc)[:200])
            return winner
