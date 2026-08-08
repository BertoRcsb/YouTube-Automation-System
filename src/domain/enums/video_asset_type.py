from enum import StrEnum


class VideoAssetType(StrEnum):
    ORIGINAL = "original"
    EDITED = "edited"
    THUMBNAIL = "thumbnail"
    SHORT = "short"
    TRANSCRIPT = "transcript"
    FRAME = "frame"
