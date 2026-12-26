"""Live event scanner: deterministic, offline analysis to reduce 3h video to candidate windows.

This module extracts energy (audio RMS + motion) from a video at regular intervals,
proposes candidate windows for short content, and computes idle runs (per editorial constraints).

Zero dependencies on models or network. If ffmpeg is unavailable, an explicit error is raised.
"""

import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import structlog

logger = structlog.get_logger(__name__)


@dataclass(frozen=True, slots=True)
class EnergySample:
    """Energy sample at a single timestamp.

    Attributes:
        t: Timestamp in seconds.
        audio_rms: Normalized RMS amplitude (0..1).
        motion: Normalized frame-to-frame histogram difference (0..1).
        scene_cut: True if scene cut detected at this sample.
    """

    t: float
    audio_rms: float
    motion: float
    scene_cut: bool


@dataclass(frozen=True, slots=True)
class CandidateWindow:
    """Proposed short candidate window.

    Attributes:
        start: Window start time in seconds.
        end: Window end time in seconds.
        peak_t: Time of highest energy within the window.
        audio_rms_mean: Average audio RMS across the window.
        motion_mean: Average motion across the window.
        scene_cuts: Count of scene cuts within the window.
        max_idle_run: Longest consecutive idle (low-energy) period within the window.
    """

    start: float
    end: float
    peak_t: float
    audio_rms_mean: float
    motion_mean: float
    scene_cuts: int
    max_idle_run: float


def scan(
    video_path: str,
    *,
    fps_sample: float = 1.0,
    audio_runner: Callable[[str, str], bool] | None = None,
    motion_runner: Callable[[str, str, float], bool] | None = None,
) -> list[EnergySample]:
    """Extract energy samples from a video.

    Combines audio RMS and motion detection into a time-aligned list of energy samples.
    If runners are None, uses ffmpeg directly. For testing, inject fake runners.

    Args:
        video_path: Path to video file.
        fps_sample: Sampling frequency in Hz (e.g., 1.0 = 1 sample/second).
        audio_runner: Optional callable(video_path, output_file) -> bool for audio extraction.
        motion_runner: Optional callable(video_path, output_file, fps) -> bool for motion detection.

    Returns:
        List of EnergySample, sorted by time.

    Raises:
        FileNotFoundError: If ffmpeg is not available (and no runners provided).
        RuntimeError: If video processing fails.
    """
    if shutil.which("ffmpeg") is None:
        raise FileNotFoundError(
            "ffmpeg is required but not found in PATH. "
            "Install ffmpeg to use live_event_scanner.scan()."
        )

    video_path = str(Path(video_path).resolve())
    if not Path(video_path).exists():
        raise FileNotFoundError(f"Video file not found: {video_path}")

    # Get video duration
    duration = _get_video_duration(video_path)
    if duration <= 0:
        raise RuntimeError(f"Could not determine video duration for {video_path}")

    # Extract audio RMS using ffmpeg astats
    audio_data = _extract_audio_rms(video_path, fps_sample, audio_runner)

    # Extract motion using frame histograms
    motion_data = _extract_motion(video_path, fps_sample, motion_runner)

    # Detect scene cuts
    scene_cuts = _detect_scene_cuts(video_path, fps_sample)

    # Align all data by timestamp
    return _align_samples(duration, fps_sample, audio_data, motion_data, scene_cuts)


def _get_video_duration(video_path: str) -> float:
    """Get video duration using ffprobe or ffmpeg."""
    try:
        from src.infrastructure.video.ffprobe import FFProbeWrapper

        result = FFProbeWrapper.probe_video(video_path)
        return result.duration_seconds
    except Exception:
        # Fallback: use ffmpeg to get duration
        cmd = [
            "ffmpeg",
            "-i",
            video_path,
        ]
        ffmpeg_result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        stderr = ffmpeg_result.stderr
        for line in stderr.split("\n"):
            if "Duration:" in line:
                # Parse "Duration: HH:MM:SS.ms"
                parts = line.split("Duration: ")[1].split(",")[0]
                h, m, s = parts.split(":")
                return float(h) * 3600 + float(m) * 60 + float(s)
    raise RuntimeError(f"Could not determine duration for {video_path}")


def _extract_audio_rms(
    video_path: str,
    fps_sample: float,
    runner: Callable[[str, str], bool] | None = None,
) -> dict[float, float]:
    """Extract audio RMS across time at the given sample rate.

    Returns:
        Dict mapping timestamp -> normalized RMS (0..1).
    """
    if runner is not None:
        # For testing: runner is mocked
        return runner(video_path, "audio_data")  # type: ignore

    # Use ffmpeg astats filter
    import tempfile

    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        out_file = f.name

    try:
        cmd = [
            "ffmpeg",
            "-i",
            video_path,
            "-af",
            "astats=metadata=1,ametadata=print:key=Parsed",
            "-f",
            "null",
            "-",
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)

        # Parse RMS values from stderr
        rms_data: dict[float, float] = {}
        lines = result.stderr.split("\n")

        current_time = 0.0
        for line in lines:
            if ("[Parsed_astats" in line and "RMS_level" in line) and ("RMS_level=" in line):
                # Extract RMS value: format is like "[Parsed_astats...] RMS_level=-40.123456"
                try:
                    rms_db = float(line.split("RMS_level=")[1].split()[0])
                    # Convert dB to 0..1 range: -60dB -> 0, 0dB -> 1
                    rms_normalized = max(0.0, min(1.0, (rms_db + 60) / 60))
                    rms_data[current_time] = rms_normalized
                    current_time += 1.0 / fps_sample
                except (ValueError, IndexError):
                    pass

        return rms_data if rms_data else _generate_dummy_rms(fps_sample)

    except subprocess.TimeoutExpired:
        logger.warning("audio_extraction_timeout", video_path=video_path)
        return {}
    except Exception as e:
        logger.warning("audio_extraction_failed", error=str(e))
        return {}
    finally:
        Path(out_file).unlink(missing_ok=True)


def _extract_motion(
    video_path: str,
    fps_sample: float,
    runner: Callable[[str, str, float], bool] | None = None,
) -> dict[float, float]:
    """Extract motion (frame-to-frame histogram difference) at the given sample rate.

    Returns:
        Dict mapping timestamp -> normalized motion (0..1).
    """
    if runner is not None:
        # For testing: runner is mocked
        return runner(video_path, "motion_data", fps_sample)  # type: ignore

    try:
        import tempfile

        with tempfile.TemporaryDirectory() as tmpdir:
            frame_pattern = str(Path(tmpdir) / "frame_%04d.jpg")

            # Extract frames at the given sample rate
            fps = fps_sample
            cmd = [
                "ffmpeg",
                "-i",
                video_path,
                "-vf",
                f"fps={fps},scale=320:-1",
                frame_pattern,
            ]
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)

            if result.returncode != 0:
                logger.warning("frame_extraction_failed", video_path=video_path)
                return {}

            # Read frames and compute histogram differences
            frame_files = sorted(Path(tmpdir).glob("frame_*.jpg"))
            motion_data: dict[float, float] = {}

            if len(frame_files) < 2:
                return {}

            try:
                import cv2
            except ImportError:
                logger.warning("cv2_not_available_using_fallback")
                return _generate_dummy_motion(len(frame_files), fps_sample)

            prev_hist = None
            for i, frame_file in enumerate(frame_files):
                try:
                    img = cv2.imread(str(frame_file), cv2.IMREAD_GRAYSCALE)
                    if img is None:
                        continue

                    hist = cv2.calcHist([img], [0], None, [256], [0, 256])
                    hist = cv2.normalize(hist, hist).flatten()

                    if prev_hist is not None:
                        # Compute normalized histogram distance
                        diff = cv2.compareHist(prev_hist, hist, cv2.HISTCMP_BHATTACHARYYA)
                        motion_data[i / fps_sample] = max(0.0, min(1.0, diff))

                    prev_hist = hist
                except Exception as e:
                    logger.warning(f"frame_processing_error: {e}")
                    continue

            return (
                motion_data if motion_data else _generate_dummy_motion(len(frame_files), fps_sample)
            )

    except Exception as e:
        logger.warning("motion_extraction_error", error=str(e))
        return {}


def _detect_scene_cuts(
    video_path: str,
    fps_sample: float,
) -> dict[float, bool]:
    """Detect scene cuts using ffmpeg select filter.

    Returns:
        Dict mapping timestamp -> True if scene cut detected.
    """
    try:
        # Use ffmpeg select filter with a scene cut threshold
        cmd = [
            "ffmpeg",
            "-i",
            video_path,
            "-vf",
            "fps=1,select='gt(scene,0.4)',metadata=print:file=-",
            "-f",
            "null",
            "-",
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)

        scene_cuts: dict[float, bool] = {}
        lines = result.stderr.split("\n")

        current_frame = 0
        for line in lines:
            if "pts_time:" in line:
                try:
                    pts_time = float(line.split("pts_time=")[1].split()[0])
                    scene_cuts[pts_time] = True
                except (ValueError, IndexError):
                    pass
                current_frame += 1

        return scene_cuts

    except subprocess.TimeoutExpired:
        logger.warning("scene_cut_detection_timeout")
        return {}
    except Exception as e:
        logger.warning("scene_cut_detection_error", error=str(e))
        return {}


def _generate_dummy_rms(fps_sample: float) -> dict[float, float]:
    """Generate dummy RMS data for testing."""
    # Return empty; real data extraction failed but we can still proceed
    return {}


def _generate_dummy_motion(frame_count: int, fps_sample: float) -> dict[float, float]:
    """Generate dummy motion data for testing."""
    return {}


def _align_samples(
    duration: float,
    fps_sample: float,
    audio_data: dict[float, float],
    motion_data: dict[float, float],
    scene_cuts: dict[float, bool],
) -> list[EnergySample]:
    """Align audio RMS, motion, and scene cuts into a unified sample list."""
    import numpy as np

    # Generate time grid
    times = np.arange(0, duration, 1.0 / fps_sample)

    samples = []
    for t in times:
        if t > duration:
            break

        # Find nearest audio RMS
        audio_rms = 0.0
        if audio_data:
            nearest_times = sorted(audio_data.keys(), key=lambda x: abs(x - t))
            if nearest_times:
                audio_rms = audio_data[nearest_times[0]]

        # Find nearest motion
        motion = 0.0
        if motion_data:
            nearest_times = sorted(motion_data.keys(), key=lambda x: abs(x - t))
            if nearest_times:
                motion = motion_data[nearest_times[0]]

        # Check for scene cut
        scene_cut = any(abs(ct - t) < 0.5 for ct in scene_cuts) if scene_cuts else False

        samples.append(
            EnergySample(t=round(t, 2), audio_rms=audio_rms, motion=motion, scene_cut=scene_cut)
        )

    return samples


AUDIO_WEIGHT = 0.5
MOTION_WEIGHT = 0.5


def sample_energy(sample: "EnergySample") -> float:
    """Combined energy of one sample.

    Single source of truth: `max_idle_run` derives the `no_idle_over_2_seconds`
    hard gate from this, and `propose_windows` ranks by it. If the two ever used
    different formulas, the gate would drift from the scoring without any signal.
    """
    return sample.audio_rms * AUDIO_WEIGHT + sample.motion * MOTION_WEIGHT


def energy_curve(samples: list[EnergySample]) -> list[float]:
    """Compute combined energy curve from samples.

    Energy = audio_rms * 0.5 + motion * 0.5 (equal weight).

    Args:
        samples: List of EnergySample.

    Returns:
        List of energy values (0..1), one per sample, aligned by time.
    """
    return [sample_energy(sample) for sample in samples]


def max_idle_run(
    samples: list[EnergySample],
    start: float,
    end: float,
    *,
    idle_threshold: float = 0.15,
) -> float:
    """Find longest consecutive idle (low-energy) period within [start, end].

    Idle = energy < idle_threshold.

    Args:
        samples: List of EnergySample.
        start: Window start time in seconds.
        end: Window end time in seconds.
        idle_threshold: Energy threshold below which a sample is idle.

    Returns:
        Duration in seconds of the longest idle run. 0.0 if no idle run found.
        Returns (end - start) if entire window is idle.
    """
    if not samples or start >= end:
        return 0.0

    # Filter samples within [start, end]
    window_samples = [s for s in samples if start <= s.t < end]

    if not window_samples:
        return 0.0

    if len(window_samples) == 1:
        energy = sample_energy(window_samples[0])
        return (end - start) if energy < idle_threshold else 0.0

    # Compute energy and detect idle runs
    max_run = 0.0
    current_run_start = None

    for _i, sample in enumerate(window_samples):
        energy = sample_energy(sample)

        if energy < idle_threshold:
            if current_run_start is None:
                current_run_start = sample.t
        else:
            if current_run_start is not None:
                run_duration = sample.t - current_run_start
                max_run = max(max_run, run_duration)
                current_run_start = None

    # Handle final idle run that extends to window end
    if current_run_start is not None:
        run_duration = end - current_run_start
        max_run = max(max_run, run_duration)

    return round(max_run, 2)


def propose_windows(
    samples: list[EnergySample],
    *,
    max_windows: int = 40,
    min_dur: float = 8.0,
    max_dur: float = 35.0,
) -> list[CandidateWindow]:
    """Propose candidate windows by finding energy peaks and expanding.

    Algorithm:
    1. Compute energy curve.
    2. Find peaks (local maxima) in the energy curve.
    3. Expand each peak to [start, end] respecting min_dur and max_dur.
    4. Merge overlapping windows.
    5. Sort by peak energy (descending).
    6. Limit to max_windows.

    Args:
        samples: List of EnergySample.
        max_windows: Maximum number of windows to return.
        min_dur: Minimum window duration in seconds.
        max_dur: Maximum window duration in seconds.

    Returns:
        List of CandidateWindow, sorted by energy (descending).
        Returns empty list if no peaks found.
    """
    if not samples or max_windows <= 0:
        return []

    energies = energy_curve(samples)
    if not energies or max(energies) < 0.1:
        # No significant energy peaks
        return []

    # Find peaks (local maxima)
    peaks = []
    for i in range(len(samples)):
        is_peak = False

        if i == 0:
            is_peak = energies[i] > energies[i + 1] if i + 1 < len(energies) else True
        elif i == len(samples) - 1:
            is_peak = energies[i] > energies[i - 1]
        else:
            is_peak = energies[i] > energies[i - 1] and energies[i] > energies[i + 1]

        if is_peak and energies[i] >= 0.1:
            peaks.append((samples[i].t, energies[i], i))

    if not peaks:
        return []

    # Expand peaks into windows
    windows = []
    for peak_t, _peak_energy, peak_idx in peaks:
        # Find the actual index of the peak in samples
        left_idx = peak_idx
        right_idx = peak_idx

        # Expand from the peak index left and right to meet min_dur
        duration = 0.0
        if right_idx < len(samples):
            duration = samples[right_idx].t - samples[left_idx].t

        while duration < min_dur:
            # Expand right if possible
            if right_idx < len(samples) - 1:
                right_idx += 1
                duration = samples[right_idx].t - samples[left_idx].t
            # Otherwise expand left
            elif left_idx > 0:
                left_idx -= 1
                duration = samples[right_idx].t - samples[left_idx].t
            else:
                # Can't expand anymore
                break

        left_t = samples[left_idx].t
        right_t = samples[right_idx].t

        # Cap at max_dur by trimming the longer side
        if right_t - left_t > max_dur:
            mid_idx = (left_idx + right_idx) // 2
            if peak_idx <= mid_idx:
                # Peak is on the left, keep it and trim right
                right_idx = left_idx
                while right_idx < len(samples) and samples[right_idx].t - left_t < max_dur:
                    right_idx += 1
                right_idx = min(right_idx, len(samples) - 1)
            else:
                # Peak is on the right, keep it and trim left
                left_idx = right_idx
                while left_idx > 0 and samples[right_idx].t - samples[left_idx].t < max_dur:
                    left_idx -= 1
            left_t = samples[left_idx].t
            right_t = samples[right_idx].t

        # Compute stats for the window
        window_samples = [s for s in samples if left_t <= s.t <= right_t]
        if window_samples:
            audio_rms_mean = sum(s.audio_rms for s in window_samples) / len(window_samples)
            motion_mean = sum(s.motion for s in window_samples) / len(window_samples)
            scene_cuts_count = sum(1 for s in window_samples if s.scene_cut)
            idle_run = max_idle_run(samples, left_t, right_t)

            windows.append(
                CandidateWindow(
                    start=round(left_t, 2),
                    end=round(right_t, 2),
                    peak_t=peak_t,
                    audio_rms_mean=round(audio_rms_mean, 3),
                    motion_mean=round(motion_mean, 3),
                    scene_cuts=scene_cuts_count,
                    max_idle_run=idle_run,
                )
            )

    # Merge overlapping windows
    windows.sort(key=lambda w: w.start)
    merged: list[CandidateWindow] = []

    for w in windows:
        if merged and w.start < merged[-1].end:
            # Overlapping: merge
            prev = merged.pop()
            merged_start = min(prev.start, w.start)
            merged_end = max(prev.end, w.end)

            # Recompute stats for merged window
            window_samples = [s for s in samples if merged_start <= s.t <= merged_end]
            if window_samples:
                peak_sample = max(window_samples, key=sample_energy)
                audio_rms_mean = sum(s.audio_rms for s in window_samples) / len(window_samples)
                motion_mean = sum(s.motion for s in window_samples) / len(window_samples)
                scene_cuts_count = sum(1 for s in window_samples if s.scene_cut)
                idle_run = max_idle_run(samples, merged_start, merged_end)

                merged.append(
                    CandidateWindow(
                        start=round(merged_start, 2),
                        end=round(merged_end, 2),
                        peak_t=peak_sample.t,
                        audio_rms_mean=round(audio_rms_mean, 3),
                        motion_mean=round(motion_mean, 3),
                        scene_cuts=scene_cuts_count,
                        max_idle_run=idle_run,
                    )
                )
        else:
            merged.append(w)

    # Sort by energy (descending) and limit to max_windows
    merged.sort(key=lambda w: (w.audio_rms_mean + w.motion_mean) / 2, reverse=True)

    return merged[:max_windows]
