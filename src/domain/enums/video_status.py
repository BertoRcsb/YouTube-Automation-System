from enum import Enum


class VideoStatus(str, Enum):
    IMPORTED = "imported"
    ANALYZING = "analyzing"
    ANALYZED = "analyzed"
    READY = "ready"
