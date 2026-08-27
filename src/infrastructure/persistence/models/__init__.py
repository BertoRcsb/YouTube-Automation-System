from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


from src.infrastructure.persistence.models.channel_model import ChannelModel
from src.infrastructure.persistence.models.edit_plan_model import EditPlanModel
from src.infrastructure.persistence.models.publication_model import PublicationModel
from src.infrastructure.persistence.models.rendered_video_asset_model import (
    RenderedVideoAssetModel,
)
from src.infrastructure.persistence.models.seo_analysis_model import SeoAnalysisModel
from src.infrastructure.persistence.models.video_asset_model import VideoAssetModel
from src.infrastructure.persistence.models.video_model import VideoModel
from src.infrastructure.persistence.models.workflow_models import (
    VidIQBudgetModel,
    WorkflowAgentRunModel,
    WorkflowApprovalModel,
    WorkflowArtifactModel,
    WorkflowAuditEventModel,
    WorkflowEvidenceModel,
    WorkflowIdempotencyModel,
    WorkflowLearningReportModel,
    WorkflowLockModel,
    WorkflowPerformanceSnapshotModel,
    WorkflowPublicationModel,
    WorkflowRunModel,
)

__all__ = [
    "Base",
    "ChannelModel",
    "VideoModel",
    "VideoAssetModel",
    "EditPlanModel",
    "RenderedVideoAssetModel",
    "SeoAnalysisModel",
    "PublicationModel",
    "WorkflowRunModel",
    "WorkflowAuditEventModel",
    "WorkflowEvidenceModel",
    "WorkflowArtifactModel",
    "WorkflowAgentRunModel",
    "WorkflowApprovalModel",
    "WorkflowPublicationModel",
    "WorkflowPerformanceSnapshotModel",
    "WorkflowLearningReportModel",
    "WorkflowIdempotencyModel",
    "WorkflowLockModel",
    "VidIQBudgetModel",
]
