import inspect
from typing import Any, cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.domain.entities.edit_plan import EditPlan, EditSegment, SegmentType
from src.domain.entities.rendered_video_asset import RenderedVideoAsset
from src.domain.entities.seo_analysis import SeoAnalysis
from src.domain.value_objects.seo_score import SeoScore
from src.domain.value_objects.tags import Tags
from src.domain.value_objects.timestamp import Timestamp
from src.domain.value_objects.title import Title
from src.infrastructure.persistence.models.edit_plan_model import EditPlanModel
from src.infrastructure.persistence.models.rendered_video_asset_model import (
    RenderedVideoAssetModel,
)
from src.infrastructure.persistence.models.seo_analysis_model import SeoAnalysisModel


class AnalysisRepositoryImpl:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def save_seo_analysis(self, analysis: SeoAnalysis) -> None:
        model = SeoAnalysisModel(
            id=analysis.id,
            video_id=analysis.video_id,
            title=analysis.title.value,
            description=analysis.description,
            tags=analysis.tags.values,
            keywords=analysis.keywords,
            hashtags=analysis.hashtags,
            seo_score=analysis.seo_score.value if analysis.seo_score is not None else None,
            recommendations=analysis.recommendations,
            created_at=analysis.created_at.replace(tzinfo=None)
            if analysis.created_at.tzinfo
            else analysis.created_at,
            updated_at=analysis.updated_at.replace(tzinfo=None)
            if analysis.updated_at.tzinfo
            else analysis.updated_at,
        )
        result = cast(Any, self.session).add(model)
        if inspect.isawaitable(result):
            await result
        await self.session.flush()

    async def find_seo_analysis_by_video(self, video_id: UUID) -> SeoAnalysis | None:
        result = await self.session.execute(
            select(SeoAnalysisModel).where(SeoAnalysisModel.video_id == video_id)
        )
        model = result.scalar_one_or_none()
        return self._seo_model_to_entity(model) if model else None

    async def save_edit_plan(self, plan: EditPlan) -> None:
        segments_data = [
            {
                "start_ms": seg.start.milliseconds,
                "end_ms": seg.end.milliseconds,
                "type": seg.segment_type.value,
                "reason": seg.reason,
            }
            for seg in plan.segments
        ]
        model = EditPlanModel(
            id=plan.id,
            video_id=plan.video_id,
            segments_data=segments_data,
            created_at=plan.created_at.replace(tzinfo=None)
            if plan.created_at.tzinfo
            else plan.created_at,
            updated_at=plan.updated_at.replace(tzinfo=None)
            if plan.updated_at.tzinfo
            else plan.updated_at,
        )
        result = cast(Any, self.session).add(model)
        if inspect.isawaitable(result):
            await result
        await self.session.flush()

    async def find_edit_plan_by_video(self, video_id: UUID) -> EditPlan | None:
        result = await self.session.execute(
            select(EditPlanModel).where(EditPlanModel.video_id == video_id)
        )
        model = result.scalar_one_or_none()
        return self._edit_plan_model_to_entity(model) if model else None

    async def save_rendered_video_asset(self, asset: RenderedVideoAsset) -> None:
        model = RenderedVideoAssetModel(
            id=asset.id,
            video_id=asset.video_id,
            file_path=asset.file_path,
            duration_seconds=asset.duration_seconds,
            width=asset.width,
            height=asset.height,
            codec_video=asset.codec_video,
            codec_audio=asset.codec_audio,
            created_at=asset.created_at.replace(tzinfo=None)
            if asset.created_at.tzinfo
            else asset.created_at,
        )
        result = cast(Any, self.session).add(model)
        if inspect.isawaitable(result):
            await result
        await self.session.flush()

    async def find_rendered_video_asset_by_video(self, video_id: UUID) -> RenderedVideoAsset | None:
        result = await self.session.execute(
            select(RenderedVideoAssetModel).where(RenderedVideoAssetModel.video_id == video_id)
        )
        model = result.scalar_one_or_none()
        return self._rendered_video_asset_model_to_entity(model) if model else None

    @staticmethod
    def _seo_model_to_entity(model: SeoAnalysisModel) -> SeoAnalysis:
        return SeoAnalysis(
            entity_id=model.id,
            video_id=model.video_id,
            title=Title(model.title),
            description=model.description,
            tags=Tags(model.tags),
            keywords=model.keywords,
            hashtags=model.hashtags,
            seo_score=SeoScore(model.seo_score) if model.seo_score is not None else None,
            recommendations=model.recommendations,
            created_at=model.created_at,
            updated_at=model.updated_at,
        )

    @staticmethod
    def _edit_plan_model_to_entity(model: EditPlanModel) -> EditPlan:
        segments = []
        segments_data = model.segments_data
        for seg_data in segments_data:
            segment = EditSegment(
                start=Timestamp(seg_data["start_ms"]),
                end=Timestamp(seg_data["end_ms"]),
                segment_type=SegmentType(seg_data["type"]),
                reason=seg_data.get("reason"),
            )
            segments.append(segment)

        return EditPlan(
            entity_id=model.id,
            video_id=model.video_id,
            segments=segments,
            created_at=model.created_at,
            updated_at=model.updated_at,
        )

    @staticmethod
    def _rendered_video_asset_model_to_entity(model: RenderedVideoAssetModel) -> RenderedVideoAsset:
        return RenderedVideoAsset(
            entity_id=model.id,
            video_id=model.video_id,
            file_path=model.file_path,
            duration_seconds=model.duration_seconds,
            width=model.width,
            height=model.height,
            codec_video=model.codec_video,
            codec_audio=model.codec_audio,
            created_at=model.created_at,
        )
