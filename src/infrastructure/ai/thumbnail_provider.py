from dataclasses import dataclass

import structlog

logger = structlog.get_logger(__name__)


@dataclass
class ThumbnailCandidate:
    """Thumbnail candidate."""

    frame_path: str
    timestamp_seconds: float
    score: float
    reason: str


class ThumbnailProvider:
    """Generate thumbnail candidates."""

    async def generate_candidates(
        self,
        frames: list[str],
        analysis: dict,
    ) -> list[ThumbnailCandidate]:
        """Generate thumbnail candidates from key frames."""
        candidates = []

        # Use key moments from analysis
        key_moments = analysis.get("key_moments", [])

        if not frames or not key_moments:
            # Fallback: use first, middle, last frames
            if frames:
                candidates.append(
                    ThumbnailCandidate(
                        frame_path=frames[0],
                        timestamp_seconds=0.0,
                        score=0.6,
                        reason="Opening frame",
                    )
                )
                if len(frames) > 2:
                    mid_idx = len(frames) // 2
                    candidates.append(
                        ThumbnailCandidate(
                            frame_path=frames[mid_idx],
                            timestamp_seconds=float(mid_idx * 5),  # 5-second intervals
                            score=0.7,
                            reason="Climax moment",
                        )
                    )
            return candidates

        # Score frames based on key moments
        for i, frame in enumerate(frames[:20]):  # Sample first 20 frames
            timestamp = i * 5.0  # Assume 5-second intervals

            # Find nearest key moment
            nearest_moment = (
                min(key_moments, key=lambda m: abs(m.get("timestamp", 0) - timestamp))
                if key_moments
                else None
            )

            score = 0.5
            reason = "Generic frame"

            if nearest_moment:
                moment_type = nearest_moment.get("type", "")
                confidence = nearest_moment.get("confidence", 0.0)
                score = 0.5 + (confidence * 0.4)

                if moment_type == "kill":
                    reason = "Kill moment"
                elif moment_type == "explosion":
                    reason = "Explosive moment"
                elif moment_type == "funny":
                    reason = "Funny moment"
                else:
                    reason = f"{moment_type} moment"

            candidates.append(
                ThumbnailCandidate(
                    frame_path=frame, timestamp_seconds=timestamp, score=score, reason=reason
                )
            )

        # Sort by score and return top 5
        candidates.sort(key=lambda x: x.score, reverse=True)
        return candidates[:5]

    async def select_best(
        self,
        candidates: list[ThumbnailCandidate],
    ) -> ThumbnailCandidate:
        """Select best thumbnail from candidates."""
        if not candidates:
            raise ValueError("No candidates provided")

        return max(candidates, key=lambda x: x.score)
