from typing import Protocol
from uuid import UUID

from src.domain.entities.edit_plan import EditPlan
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
