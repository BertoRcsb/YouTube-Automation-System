from sqlalchemy.orm import declarative_base

Base = declarative_base()

from src.infrastructure.persistence.models.channel_model import ChannelModel
from src.infrastructure.persistence.models.edit_plan_model import EditPlanModel
from src.infrastructure.persistence.models.publication_model import PublicationModel
from src.infrastructure.persistence.models.seo_analysis_model import SeoAnalysisModel
from src.infrastructure.persistence.models.video_asset_model import VideoAssetModel
from src.infrastructure.persistence.models.video_model import VideoModel

__all__ = [
    "Base",
    "ChannelModel",
    "VideoModel",
    "VideoAssetModel",
    "EditPlanModel",
    "SeoAnalysisModel",
    "PublicationModel",
]
