from enum import Enum


class VideoAssetType(str, Enum):
    ORIGINAL = "original"
    EDITED = "edited"
    THUMBNAIL = "thumbnail"
    SHORT = "short"
    TRANSCRIPT = "transcript"
    FRAME = "frame"
