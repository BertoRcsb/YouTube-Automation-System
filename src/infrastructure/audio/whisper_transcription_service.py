"""Whisper-based audio transcription service using faster-whisper."""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import structlog

if TYPE_CHECKING:
    from faster_whisper import WhisperModel

logger = structlog.get_logger(__name__)

# Lazy-load faster_whisper to avoid import overhead if not used. Cache by
# model/device/compute tuple so retries cannot silently reuse the wrong model.
_whisper_models: dict[tuple[str, str, str], WhisperModel] = {}


@dataclass
class TranscriptionSegment:
    """A segment of transcribed audio with timing."""

    start_seconds: float
    end_seconds: float
    text: str


@dataclass
class TranscriptionResult:
    """Result of audio transcription."""

    full_text: str
    segments: list[TranscriptionSegment]
    language: str = "en"
    duration_seconds: float = 0.0


class WhisperTranscriptionService:
    """Transcribe audio using faster-whisper (CTranslate2 backend, fast on CPU)."""

    def __init__(
        self,
        model_size: str = "small",
        device: str = "cpu",
        compute_type: str = "int8",
        language: str | None = None,
    ):
        """
        Initialize Whisper transcription service.

        Args:
            model_size: Model size ('tiny', 'small', 'medium', 'large'). Default 'small' (~450MB)
            device: Device to use ('cpu' or 'cuda'). Default 'cpu'
            compute_type: Compute type ('int8', 'int16', 'float16', 'float32'). Default 'int8' (quantized)
            language: ISO-639-1 language code (e.g., 'en', 'pt', 'es'). Default None (auto-detect)
        """
        self.model_size = model_size
        self.device = device
        self.compute_type = compute_type
        self.language = language  # None = auto-detect
        self._model = None

    def _get_model(self) -> WhisperModel:
        """Lazily load and cache Whisper model (loaded once per process)."""
        global _whisper_models

        configured = (
            Path(os.getenv("WHISPER_MODEL_PATH", "")).expanduser()
            if os.getenv("WHISPER_MODEL_PATH")
            else None
        )
        local_cache = Path.home() / ".cache" / f"faster-whisper-{self.model_size}"
        model_source = (
            configured
            if configured and configured.is_dir()
            else local_cache
            if local_cache.is_dir()
            else self.model_size
        )
        cache_key = (str(model_source), self.device, self.compute_type)
        if cache_key in _whisper_models:
            return _whisper_models[cache_key]

        try:
            from faster_whisper import WhisperModel

            logger.info(
                "loading_whisper_model",
                model_size=self.model_size,
                device=self.device,
                compute_type=self.compute_type,
            )

            model = WhisperModel(
                str(model_source),
                device=self.device,
                compute_type=self.compute_type,
            )
            _whisper_models[cache_key] = model
            logger.info("whisper_model_loaded", model_size=self.model_size)
            return model
        except ImportError as exc:
            logger.error("faster_whisper_not_installed")
            raise RuntimeError("faster-whisper not installed") from exc

    def transcribe(self, audio_path: str) -> TranscriptionResult:
        """
        Transcribe an audio file to text.

        Args:
            audio_path: Path to audio file (.wav, .mp3, .m4a, .flac, etc.)

        Returns:
            TranscriptionResult with full text and segment-level timings
        """
        audio_file = Path(audio_path)

        if not audio_file.exists():
            logger.error("audio_file_not_found", path=audio_path)
            raise FileNotFoundError(audio_path)

        try:
            model = self._get_model()

            logger.info(
                "transcribing_audio", audio_path=audio_path, size_mb=audio_file.stat().st_size / 1e6
            )

            # Transcribe with segment-level accuracy
            # language=None triggers auto-detection; set self.language for specific language
            import numpy as np

            result_segments = []
            full_text_parts = []
            offset = 0.0
            language = self.language
            # Keep FFT/VAD memory bounded on multi-hour VODs. Prefer a quiet
            # boundary near the end of each minute and carry the tail forward.
            import tempfile

            with tempfile.TemporaryFile() as pcm:
                subprocess.run(
                    [
                        "ffmpeg",
                        "-nostdin",
                        "-v",
                        "error",
                        "-i",
                        str(audio_file),
                        "-map",
                        "0:a:0",
                        "-ac",
                        "1",
                        "-ar",
                        "16000",
                        "-f",
                        "f32le",
                        "pipe:1",
                    ],
                    stdout=pcm,
                    stderr=subprocess.PIPE,
                    check=True,
                )
                pcm.seek(0)
                while block := pcm.read(60 * 16000 * 4):
                    samples = np.frombuffer(block, dtype="<f4")
                    if len(samples) == 60 * 16000:
                        tail = samples[-5 * 16000 :].reshape(-1, 320)
                        quiet = int(np.argmin(np.mean(tail * tail, axis=1)))
                        boundary = len(samples) - len(tail) * 320 + (quiet + 1) * 320
                        pcm.seek(-(len(samples) - boundary) * 4, 1)
                        samples = samples[:boundary]
                    segments, info = model.transcribe(
                        samples,
                        language=language,
                        temperature=0.0,
                        beam_size=5,
                        vad_filter=True,
                        vad_parameters={"min_silence_duration_ms": 500},
                        condition_on_previous_text=False,
                        compression_ratio_threshold=2.4,
                        log_prob_threshold=-1.0,
                        no_speech_threshold=0.6,
                    )
                    for segment in segments:
                        words = segment.text.strip()
                        if words:
                            result_segments.append(
                                TranscriptionSegment(
                                    start_seconds=offset + segment.start,
                                    end_seconds=offset + segment.end,
                                    text=words,
                                )
                            )
                            full_text_parts.append(words)
                            language = language or info.language
                    offset += len(samples) / 16000
            full_text = " ".join(full_text_parts)

            logger.info(
                "transcription_complete",
                duration_seconds=offset,
                segment_count=len(result_segments),
                full_text_length=len(full_text),
                language=language,
            )

            return TranscriptionResult(
                full_text=full_text,
                segments=result_segments,
                language=language or "und",
                duration_seconds=offset,
            )

        except Exception as exc:
            logger.error("transcription_error", audio_path=audio_path, error=str(exc))
            raise
