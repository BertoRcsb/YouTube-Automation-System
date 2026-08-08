from enum import StrEnum


class VideoStatus(StrEnum):
    IMPORTED = "imported"
    ANALYZING = "analyzing"
    ANALYZED = "analyzed"
    READY = "ready"
