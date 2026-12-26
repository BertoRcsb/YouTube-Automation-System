"""Orchestrate local content analysis: ffmpeg extraction + Whisper transcription + Claude vision."""

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import structlog

from src.application.ports.ai_provider import AiProvider
from src.domain.value_objects.content_identity import ContentIdentity
from src.infrastructure.audio.whisper_transcription_service import WhisperTranscriptionService
from src.infrastructure.video.ffmpeg_processor import FFMpegProcessor, FrameSample
from src.infrastructure.video.ffprobe import FFProbeWrapper

logger = structlog.get_logger(__name__)


@dataclass
class LocalContentAnalysisResult:
    """Complete result of local content analysis."""

    probe_result: Any  # FFProbeResult (duration_seconds, width, height, fps)
    transcript: str  # Full text transcript from Whisper
    transcript_status: str  # AVAILABLE, UNAVAILABLE, FAILED
    transcript_segments: list[dict]  # Segment-level breakdown
    ai_analysis: Any  # VideoAnalysisResult (key_moments, pacing_issues, engagement_score, scenes)
    frame_samples: list[FrameSample]  # Paths + immutable timestamps from extraction

    transcript_error: str | None = None

    @property
    def frame_paths(self) -> list[str]:
        return [sample.path for sample in self.frame_samples]


_FILENAME_NOISE = re.compile(
    r"\b(\d{2,4}[-._]\d{1,2}[-._]\d{1,4}|\d+p|\d+fps|final|edit(ed)?|clip|raw|video|gameplay|replay|\d+)\b",
    re.IGNORECASE,
)


def derive_heuristic_identity(metadata: dict[str, Any], video_path: str) -> ContentIdentity | None:
    """Best-effort, low-confidence identity from metadata or filename.

    Used when no semantic (vision) provider produced an identity. Confidence is
    capped at 0.3 so it never passes the automatic-use threshold on its own.
    """
    game = str(metadata.get("game") or "").strip()
    title = str(metadata.get("title") or "").strip()
    if game and game.lower() != "unknown game":
        return ContentIdentity(
            game=game,
            subject=title,
            content_type="gameplay",
            confidence=0.3,
            evidence=(f"metadata:game={game}",),
        )

    stem = Path(video_path).stem
    cleaned = _FILENAME_NOISE.sub(" ", stem.replace("_", " ").replace("-", " "))
    cleaned = " ".join(cleaned.split()).strip()
    if cleaned:
        return ContentIdentity(
            game=cleaned.title(),
            subject=title or cleaned,
            content_type="gameplay",
            confidence=0.2,
            evidence=(f"filename:{Path(video_path).name}",),
        )
    return None


async def run_local_content_analysis(
    video_path: str,
    storage_path: str,
    video_id: str,
    metadata: dict[str, Any],
    ai_provider: AiProvider,
    whisper_model_size: str = "small",
    whisper_device: str = "cpu",
    whisper_compute_type: str = "int8",
    whisper_language: str | None = None,
) -> LocalContentAnalysisResult:
    """
    Perform complete local video analysis: extract frames/audio, transcribe, analyze with Claude vision.

    Args:
        video_path: Path to video file (local or accessible)
        storage_path: Storage root for extracting frames/audio temporarily
        video_id: Video identifier for naming working directories
        metadata: Video metadata (title, description, duration, game, language, etc.)
        ai_provider: AiProvider instance (external or local visual analyzer)
        whisper_model_size: Whisper model size ('small', 'medium', etc.)
        whisper_device: CPU or CUDA device
        whisper_compute_type: Quantization type for Whisper
        whisper_language: ISO-639-1 language code (e.g., 'en', 'pt'). If None, auto-detect from Whisper.

    Returns:
        LocalContentAnalysisResult with probe, transcript, and AI analysis
    """
    video_file = Path(video_path)

    if not video_file.exists():
        raise FileNotFoundError(f"Video file not found: {video_path}")

    logger.info("run_local_content_analysis_start", video_path=video_path, video_id=video_id)

    # Step 1: Probe video metadata
    probe_result = FFProbeWrapper.probe_video(str(video_file))
    logger.info(
        "video_probed",
        duration_seconds=probe_result.duration_seconds,
        width=probe_result.width,
        height=probe_result.height,
        fps=probe_result.fps,
    )

    # Step 2: Extract frames (with ≥95% duration coverage and 4K proxy handling)
    frames_dir = Path(storage_path) / "working" / str(video_id) / "frames"
    frame_samples, frame_interval_seconds = FFMpegProcessor.extract_frames(
        str(video_file),
        str(frames_dir),
        interval_seconds=None,  # Calculate dynamically for ≥95% coverage
        max_frames=100,
        video_duration=probe_result.duration_seconds,
        probe_result=probe_result,  # Pass for 4K proxy detection
    )
    logger.info(
        "frames_extracted",
        frame_count=len(frame_samples),
        frames_dir=frames_dir,
        video_resolution=f"{probe_result.width}x{probe_result.height}",
    )

    metadata = dict(metadata)
    metadata.setdefault("duration_seconds", probe_result.duration_seconds)
    metadata.setdefault("width", probe_result.width)
    metadata.setdefault("height", probe_result.height)
    metadata.setdefault("fps", probe_result.fps)
    metadata.setdefault("codec_video", probe_result.codec_video)
    metadata.setdefault("codec_audio", probe_result.codec_audio)

    # Step 3: Extract and transcribe audio on a best-effort basis.
    audio_dir = Path(storage_path) / "working" / str(video_id)
    audio_path = audio_dir / "audio.wav"
    transcript_text = ""
    transcript_segments: list[dict] = []
    transcript_status = "UNAVAILABLE"
    transcript_error: str | None = None
    detected_language = None
    try:
        if metadata.get("enable_whisper", True):
            FFMpegProcessor.extract_audio(str(video_file), str(audio_path))
            logger.info("audio_extracted", audio_path=audio_path)

            # Use provided language or auto-detect from metadata or allow Whisper auto-detection
            language_for_transcription = whisper_language or metadata.get("language")
            whisper_service = WhisperTranscriptionService(
                model_size=whisper_model_size,
                device=whisper_device,
                compute_type=whisper_compute_type,
                language=language_for_transcription,
            )
            transcription_result = whisper_service.transcribe(str(audio_path))
            transcript_text = transcription_result.full_text
            detected_language = transcription_result.language
            transcript_segments = [
                {
                    "start": seg.start_seconds,
                    "end": seg.end_seconds,
                    "text": seg.text,
                }
                for seg in transcription_result.segments
            ]
            transcript_status = "AVAILABLE" if transcript_text.strip() else "NO_SPEECH"
            logger.info(
                "audio_transcribed",
                transcript_length=len(transcript_text),
                segment_count=len(transcript_segments),
                detected_language=detected_language,
            )
        else:
            transcript_status = "UNAVAILABLE"
    except Exception as exc:
        transcript_status = "FAILED"
        transcript_error = str(exc)[:160]
        logger.warning("transcription_unavailable_continuing", error=str(exc))

    # Step 4: Analyze with Claude Vision
    frames_analysis = {
        "frame_samples": frame_samples,
        "frame_paths": [sample.path for sample in frame_samples],
        "frame_interval_seconds": frame_interval_seconds,  # Retained for logging only
    }

    # Enrich transcript with metadata for better context
    language_info = f"[Language: {detected_language}]" if detected_language else ""
    enriched_transcript = f"""[Video: {metadata.get("title", "Untitled")}]
[Game: {metadata.get("game", "Unknown")}]
[Duration: {probe_result.duration_seconds:.0f}s]
[Frames analyzed: {len(frame_samples)}]
{language_info}

Transcript:
{transcript_text if transcript_text else f"[Transcript {transcript_status}{': ' + transcript_error if transcript_error else ''}]"}"""

    ai_analysis = await ai_provider.analyze_video(
        transcript=enriched_transcript,
        metadata=metadata,
        frames_analysis=frames_analysis,
    )
    if getattr(ai_analysis, "identity", None) is None:
        heuristic = derive_heuristic_identity(metadata, video_path)
        if heuristic is not None:
            ai_analysis.identity = heuristic
            logger.info(
                "identity_heuristic_applied", game=heuristic.game, confidence=heuristic.confidence
            )

    logger.info(
        "video_analyzed",
        scene_count=len(ai_analysis.scenes) if ai_analysis.scenes else 0,
        key_moment_count=len(ai_analysis.key_moments),
        engagement_score=ai_analysis.engagement_score,
    )

    result = LocalContentAnalysisResult(
        probe_result=probe_result,
        transcript=transcript_text,
        transcript_status=transcript_status,
        transcript_error=transcript_error,
        transcript_segments=transcript_segments,
        ai_analysis=ai_analysis,
        frame_samples=frame_samples,
    )

    logger.info("run_local_content_analysis_complete", video_id=video_id)
    return result
