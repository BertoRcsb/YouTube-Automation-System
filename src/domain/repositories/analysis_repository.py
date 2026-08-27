from typing import Protocol
from uuid import UUID

from src.domain.entities.edit_plan import EditPlan
from src.domain.entities.rendered_video_asset import RenderedVideoAsset
from src.domain.entities.seo_analysis import SeoAnalysis


class AnalysisRepository(Protocol):
    async def save_seo_analysis(self, analysis: SeoAnalysis) -> None:
        """Persist SEO analysis."""
        ...

    async def find_seo_analysis_by_video(self, video_id: UUID) -> SeoAnalysis | None:
        """Retrieve SEO analysis for a video."""
        ...

    async def save_edit_plan(self, plan: EditPlan) -> None:
        """Persist an edit plan."""
        ...

    async def find_edit_plan_by_video(self, video_id: UUID) -> EditPlan | None:
        """Retrieve edit plan for a video."""
        ...

    async def save_rendered_video_asset(self, asset: RenderedVideoAsset) -> None:
        """Persist a rendered video asset."""
        ...

    async def find_rendered_video_asset_by_video(self, video_id: UUID) -> RenderedVideoAsset | None:
        """Retrieve rendered video asset for a video."""
        ...
