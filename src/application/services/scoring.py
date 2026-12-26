"""Score image quality for thumbnail selection."""

import structlog

logger = structlog.get_logger(__name__)


def score_image(path: str) -> dict:
    """Score image quality metrics: sharpness, contrast, brightness, entropy.

    Args:
        path: Path to image file

    Returns:
        Dictionary with keys: sharpness, contrast, brightness, entropy, score
    """
    from PIL import Image, ImageFilter, ImageStat

    img = Image.open(path).convert("L")
    edges = img.filter(ImageFilter.FIND_EDGES)
    sharpness = ImageStat.Stat(edges).var[0]
    contrast = ImageStat.Stat(img).stddev[0]
    brightness = ImageStat.Stat(img).mean[0]
    entropy = img.entropy()
    score = (
        (min(sharpness, 3000.0) / 3000.0) * 0.35
        + (min(contrast, 80.0) / 80.0) * 0.35
        + (min(entropy, 8.0) / 8.0) * 0.3
    )
    penalty = 0.5 if brightness < 30 or brightness > 225 else 0.0
    return {
        "sharpness": round(sharpness, 1),
        "contrast": round(contrast, 1),
        "brightness": round(brightness, 1),
        "entropy": round(entropy, 2),
        "score": round(max(score - penalty, 0.0), 4),
    }
