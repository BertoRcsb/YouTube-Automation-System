"""Whisper-based audio transcription service using faster-whisper."""

import os
from dataclasses import dataclass
from pathlib import Path

import structlog

logger = structlog.get_logger(__name__)

# Lazy-load faster_whisper to avoid import overhead if not used. Cache by
# model/device/compute tuple so retries cannot silently reuse the wrong model.
_whisper_models = {}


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
        self, model_size: str = "small", device: str = "cpu", compute_type: str = "int8",
        language: str | None = None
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

    def _get_model(self):
        """Lazily load and cache Whisper model (loaded once per process)."""
        global _whisper_models

        configured = Path(os.getenv("WHISPER_MODEL_PATH", "")).expanduser() if os.getenv("WHISPER_MODEL_PATH") else None
        local_cache = Path.home() / ".cache" / f"faster-whisper-{self.model_size}"
        model_source = configured if configured and configured.is_dir() else local_cache if local_cache.is_dir() else self.model_size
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
            return TranscriptionResult(full_text="", segments=[])

        try:
            model = self._get_model()

            logger.info("transcribing_audio", audio_path=audio_path, size_mb=audio_file.stat().st_size / 1e6)

            # Transcribe with segment-level accuracy
            # language=None triggers auto-detection; set self.language for specific language
            segments, info = model.transcribe(
                str(audio_file),
                language=self.language,  # None = auto-detect, or specify ISO-639-1 code (e.g. 'en', 'pt', 'es')
                temperature=0.0,
                beam_size=5,
                vad_filter=True,
                vad_parameters={"min_silence_duration_ms": 500},
                condition_on_previous_text=False,
                compression_ratio_threshold=2.4,
                log_prob_threshold=-1.0,
                no_speech_threshold=0.6,
            )

            # Collect segments
            result_segments = []
            full_text_parts = []

            for segment in segments:
                result_segments.append(
                    TranscriptionSegment(
                        start_seconds=segment.start,
                        end_seconds=segment.end,
                        text=segment.text.strip(),
                    )
                )
                if segment.text.strip():
                    full_text_parts.append(segment.text.strip())

            full_text = " ".join(full_text_parts)

            logger.info(
                "transcription_complete",
                duration_seconds=info.duration,
                segment_count=len(result_segments),
                full_text_length=len(full_text),
                language=info.language,
            )

            return TranscriptionResult(
                full_text=full_text,
                segments=result_segments,
                language=info.language or "en",
                duration_seconds=info.duration,
            )

        except Exception as exc:
            logger.error("transcription_error", audio_path=audio_path, error=str(exc))
            # Return empty result instead of failing — allows pipeline to continue with no audio text
            return TranscriptionResult(full_text="", segments=[])
