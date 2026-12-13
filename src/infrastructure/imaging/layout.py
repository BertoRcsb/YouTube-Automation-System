"""Layout rules and placement heuristics for thumbnail composition."""

from __future__ import annotations

from dataclasses import dataclass

from PIL import Image

CANVAS: tuple[int, int] = (1280, 720)
DURATION_BADGE_ZONE: tuple[int, int, int, int] = (1100, 640, 1280, 720)
MOBILE_SAFE_MARGIN = 24


@dataclass(frozen=True)
class Box:
    left: int
    top: int
    right: int
    bottom: int

    def area(self) -> int:
        return max(0, self.right - self.left) * max(0, self.bottom - self.top)

    def overlaps(self, other: "Box") -> bool:
        left = max(self.left, other.left)
        top = max(self.top, other.top)
        right = min(self.right, other.right)
        bottom = min(self.bottom, other.bottom)
        return left < right and top < bottom


def _overlap_area(a: Box, b: Box) -> int:
    left = max(a.left, b.left)
    top = max(a.top, b.top)
    right = min(a.right, b.right)
    bottom = min(a.bottom, b.bottom)
    if left >= right or top >= bottom:
        return 0
    return (right - left) * (bottom - top)


def place_text(
    text_box_size: tuple[int, int],
    subject_box: Box | None,
    *,
    prefer: tuple[str, ...] = ("top", "left-stacked", "center"),
) -> tuple[int, int]:
    """Try positions in `prefer` order; pick the first that doesn't overlap subject_box by >10% of text area."""
    w, h = text_box_size
    cw, ch = CANVAS

    positions: dict[str, tuple[int, int]] = {
        "top": ((cw - w) // 2, 40),
        "left-stacked": (50, 40),
        "center": ((cw - w) // 2, (ch - h) // 2),
    }

    text_area = max(1, w * h)
    last_pos = positions.get(prefer[-1], (40, 40)) if prefer else (40, 40)

    for name in prefer:
        pos = positions.get(name)
        if pos is None:
            continue
        last_pos = pos
        if subject_box is None:
            return pos
        x0, y0 = pos
        candidate = Box(left=x0, top=y0, right=x0 + w, bottom=y0 + h)
        overlap = _overlap_area(candidate, subject_box)
        if overlap <= 0.10 * text_area:
            return pos

    return last_pos


def text_area_ratio(mask: Image.Image) -> float:
    """Fraction of CANVAS pixels where mask is non-zero."""
    import numpy as np

    arr = np.asarray(mask)
    total = arr.shape[0] * arr.shape[1]
    nonzero = int(np.count_nonzero(arr))
    return nonzero / total if total else 0.0


def subject_area_ratio(box: Box) -> float:
    return box.area() / (CANVAS[0] * CANVAS[1])


def assert_rules(
    *,
    text_box: Box,
    text_mask: Image.Image,
    subject_box: Box | None,
    face_box: Box | None,
    badge_box: Box | None,
) -> list[str]:
    violations: list[str] = []
    if text_area_ratio(text_mask) > 0.40:
        violations.append("TEXT_OVER_40PCT")
    if face_box is not None and text_box.overlaps(face_box):
        violations.append("TEXT_COVERS_FACE")
    if subject_box is not None and subject_area_ratio(subject_box) < 0.35:
        violations.append("SUBJECT_UNDER_35PCT")
    if badge_box is not None and badge_box.overlaps(Box(*DURATION_BADGE_ZONE)):
        violations.append("IN_DURATION_ZONE")
    return violations
