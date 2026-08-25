"""Orchestrate local content analysis: ffmpeg extraction + Whisper transcription + Claude vision."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import structlog

from src.application.ports.ai_provider import AiProvider
from src.infrastructure.audio.whisper_transcription_service import WhisperTranscriptionService
from src.infrastructure.video.ffmpeg_processor import FFMpegProcessor
from src.infrastructure.video.ffprobe import FFProbeWrapper

logger = structlog.get_logger(__name__)


@dataclass
class LocalContentAnalysisResult:
    """Complete result of local content analysis."""

    probe_result: Any  # FFProbeResult (duration_seconds, width, height, fps)
    transcript: str  # Full text transcript from Whisper
    transcript_segments: list[dict]  # Segment-level breakdown
    ai_analysis: Any  # VideoAnalysisResult (key_moments, pacing_issues, engagement_score, scenes)
    frame_paths: list[str]  # Paths to extracted frames (for cache/re-use)


async def run_local_content_analysis(
    video_path: str,
    storage_path: str,
    video_id: str,
    metadata: dict[str, Any],
    ai_provider: AiProvider,
    whisper_model_size: str = "small",
    whisper_device: str = "cpu",
    whisper_compute_type: str = "int8",
) -> LocalContentAnalysisResult:
    """
    Perform complete local video analysis: extract frames/audio, transcribe, analyze with Claude vision.

    Args:
        video_path: Path to video file (local or accessible)
        storage_path: Storage root for extracting frames/audio temporarily
        video_id: Video identifier for naming working directories
        metadata: Video metadata (title, description, duration, game, etc.)
        ai_provider: AiProvider instance (e.g., ClaudeVisionProvider)
        whisper_model_size: Whisper model size ('small', 'medium', etc.)
        whisper_device: CPU or CUDA device
        whisper_compute_type: Quantization type for Whisper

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

    # Step 2: Extract frames
    frames_dir = Path(storage_path) / "working" / str(video_id) / "frames"
    frames = FFMpegProcessor.extract_frames(
        str(video_file), str(frames_dir), interval_seconds=5.0, max_frames=100
    )
    logger.info("frames_extracted", frame_count=len(frames), frames_dir=frames_dir)

    # Step 3: Extract and transcribe audio
    audio_dir = Path(storage_path) / "working" / str(video_id)
    audio_path = audio_dir / "audio.wav"
    FFMpegProcessor.extract_audio(str(video_file), str(audio_path))
    logger.info("audio_extracted", audio_path=audio_path)

    whisper_service = WhisperTranscriptionService(
        model_size=whisper_model_size, device=whisper_device, compute_type=whisper_compute_type
    )
    transcription_result = whisper_service.transcribe(str(audio_path))
    logger.info(
        "audio_transcribed",
        transcript_length=len(transcription_result.full_text),
        segment_count=len(transcription_result.segments),
    )

    # Step 4: Analyze with Claude Vision
    frames_analysis = {"frame_paths": frames}

    # Enrich transcript with metadata for better context
    enriched_transcript = f"""[Video: {metadata.get('title', 'Untitled')}]
[Game: {metadata.get('game', 'Unknown')}]
[Duration: {probe_result.duration_seconds:.0f}s]
[Frames analyzed: {len(frames)}]

Transcript:
{transcription_result.full_text if transcription_result.full_text else "[No speech detected or transcription unavailable]"}"""

    ai_analysis = await ai_provider.analyze_video(
        transcript=enriched_transcript,
        metadata=metadata,
        frames_analysis=frames_analysis,
    )
    logger.info(
        "video_analyzed",
        scene_count=len(ai_analysis.scenes) if ai_analysis.scenes else 0,
        key_moment_count=len(ai_analysis.key_moments),
        engagement_score=ai_analysis.engagement_score,
    )

    result = LocalContentAnalysisResult(
        probe_result=probe_result,
        transcript=transcription_result.full_text,
        transcript_segments=[
            {
                "start": seg.start_seconds,
                "end": seg.end_seconds,
                "text": seg.text,
            }
            for seg in transcription_result.segments
        ],
        ai_analysis=ai_analysis,
        frame_paths=frames,
    )

    logger.info("run_local_content_analysis_complete", video_id=video_id)
    return result
