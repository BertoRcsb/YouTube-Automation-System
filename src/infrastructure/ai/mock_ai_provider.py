import structlog

from src.application.ports.ai_provider import (
    AiProvider,
    KeyMoment,
    PacingIssue,
    VideoAnalysisResult,
)
from src.domain.value_objects.timestamp import Timestamp

logger = structlog.get_logger(__name__)


class MockAiProvider:
    """Mock AI provider for development and testing."""

    async def analyze_video(
        self,
        transcript: str,
        metadata: dict,
        frames_analysis: dict | None = None,
    ) -> VideoAnalysisResult:
        """
        Analyze video using mock data.

        This is a placeholder that returns synthetic results.
        Replace with real AI provider implementation.
        """
        logger.info("mock_analysis_start", title=metadata.get("title"))

        # Parse transcript to find potential moments
        key_moments = self._extract_key_moments(transcript, metadata)
        pacing_issues = self._identify_pacing_issues(transcript)
        recommendations = self._generate_recommendations(metadata)

        engagement_score = min(
            100.0,
            25.0 + len(key_moments) * 5.0 + len(pacing_issues) * 3.0,
        )

        logger.info(
            "mock_analysis_complete",
            key_moments=len(key_moments),
            pacing_issues=len(pacing_issues),
            engagement_score=engagement_score,
        )

        return VideoAnalysisResult(
            key_moments=key_moments,
            pacing_issues=pacing_issues,
            engagement_score=engagement_score,
            recommendations=recommendations,
        )

    @staticmethod
    def _extract_key_moments(transcript: str, metadata: dict) -> list[KeyMoment]:
        """Extract potential key moments from transcript."""
        moments = []

        keywords = [
            ("kill", "kill", 0.9),
            ("dead", "kill", 0.8),
            ("explosion", "explosion", 0.85),
            ("funny", "funny", 0.7),
            ("wow", "highlight", 0.6),
            ("amazing", "highlight", 0.65),
            ("incredible", "highlight", 0.65),
        ]

        # Simple keyword-based extraction
        words = transcript.lower().split()
        for i, word in enumerate(words):
            for keyword, moment_type, confidence in keywords:
                if keyword in word:
                    # Estimate timestamp: rough position in transcript
                    position_ratio = i / max(len(words), 1)
                    game_title = metadata.get("title", "")

                    # Estimate video duration
                    duration = metadata.get("duration_seconds", 3600)
                    timestamp_ms = int(position_ratio * duration * 1000)

                    moment = KeyMoment(
                        timestamp=Timestamp(max(0, timestamp_ms)),
                        moment_type=moment_type,
                        description=f"Potential {moment_type} moment detected",
                        confidence=confidence,
                    )
                    moments.append(moment)
                    break

        return moments[:20]  # Max 20 moments

    @staticmethod
    def _identify_pacing_issues(transcript: str) -> list[PacingIssue]:
        """Identify potential pacing issues."""
        issues = []

        # Look for long stretches without action
        lines = transcript.split("\n")
        consecutive_quiet = 0

        for i, line in enumerate(lines):
            line_lower = line.lower()

            # Words indicating slow moments
            quiet_words = ["wait", "loading", "pause", "nothing", "silence"]
            is_quiet = any(w in line_lower for w in quiet_words)

            if is_quiet:
                consecutive_quiet += 1
            else:
                if consecutive_quiet >= 3:
                    # Estimate timestamps
                    position_ratio = max(0, i - consecutive_quiet) / max(len(lines), 1)
                    duration = 3600
                    start_ms = int(position_ratio * duration * 1000)
                    end_ms = int((position_ratio + 0.1) * duration * 1000)

                    issue = PacingIssue(
                        start=Timestamp(start_ms),
                        end=Timestamp(end_ms),
                        issue_type="slow_pacing",
                        severity=0.6,
                    )
                    issues.append(issue)

                consecutive_quiet = 0

        return issues

    @staticmethod
    def _generate_recommendations(metadata: dict) -> list[str]:
        """Generate recommendations based on metadata."""
        recommendations = [
            "Add more B-roll footage during slow moments",
            "Consider tighter pacing in the middle section",
            "Highlight the most exciting moments with graphics",
            "Add chapter markers at natural breaks",
            "Consider adding audio effects for transitions",
        ]

        # Game-specific recommendations
        game = metadata.get("game", "").lower()
        if "arma" in game or "tactical" in game:
            recommendations.insert(0, "Emphasize tactical decisions and strategy")
        elif "racing" in game:
            recommendations.insert(0, "Focus on competitive moments and close races")

        return recommendations[:5]
