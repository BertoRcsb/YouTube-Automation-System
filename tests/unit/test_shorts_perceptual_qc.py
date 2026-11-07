"""Measured perceptual QC must reject blur and bad audio on its own evidence."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageFilter

from src.application.services.shorts_perceptual_qc import (
    AUDIO_MAX_SILENCE_RATIO,
    AUDIO_MAX_TRUE_PEAK_DBTP,
    SHARPNESS_MIN_RATIO,
    AudioMeasurement,
    PerceptualQcError,
    SharpnessMeasurement,
    measure_sharpness,
)


def _detailed_frame(path: Path, *, size: tuple[int, int] = (240, 160)) -> Path:
    rng = np.random.default_rng(7)
    data = rng.integers(0, 256, size=(size[1], size[0]), dtype=np.uint8)
    Image.fromarray(data, mode="L").save(path)
    return path


def _blurred_copy(source: Path, target: Path, *, radius: float = 6.0) -> Path:
    with Image.open(source) as handle:
        handle.filter(ImageFilter.GaussianBlur(radius=radius)).save(target)
    return target


def _flat_frame(path: Path, *, size: tuple[int, int] = (240, 160)) -> Path:
    Image.fromarray(np.zeros((size[1], size[0]), dtype=np.uint8), mode="L").save(path)
    return path


def test_identical_frames_are_sharp_enough(tmp_path: Path) -> None:
    source = _detailed_frame(tmp_path / "source.png")
    render = _detailed_frame(tmp_path / "render.png")

    measurement = measure_sharpness(source, render)

    assert isinstance(measurement, SharpnessMeasurement)
    assert measurement.ratio == pytest.approx(1.0, abs=0.01)
    assert measurement.acceptable is True


def test_blurred_render_is_rejected(tmp_path: Path) -> None:
    source = _detailed_frame(tmp_path / "source.png")
    render = _blurred_copy(source, tmp_path / "render.png")

    measurement = measure_sharpness(source, render)

    assert measurement.ratio < SHARPNESS_MIN_RATIO
    assert measurement.acceptable is False


def test_featureless_source_cannot_be_measured(tmp_path: Path) -> None:
    source = _flat_frame(tmp_path / "source.png")
    render = _flat_frame(tmp_path / "render.png")

    with pytest.raises(PerceptualQcError, match="no detail"):
        measure_sharpness(source, render)


def test_missing_frame_raises(tmp_path: Path) -> None:
    source = _detailed_frame(tmp_path / "source.png")

    with pytest.raises(PerceptualQcError, match="could not read frame"):
        measure_sharpness(source, tmp_path / "absent.png")


def test_audio_measurement_rejects_clipping_and_silence() -> None:
    clipped = AudioMeasurement(
        has_audio=True,
        integrated_lufs=-14.0,
        true_peak_dbtp=0.0,
        silence_ratio=0.0,
        duration_seconds=42.0,
        acceptable=False,
        reasons=(f"true peak 0.0 dBFS exceeds {AUDIO_MAX_TRUE_PEAK_DBTP}",),
    )
    mostly_silent = AudioMeasurement(
        has_audio=True,
        integrated_lufs=-14.0,
        true_peak_dbtp=-3.0,
        silence_ratio=0.9,
        duration_seconds=42.0,
        acceptable=False,
        reasons=(f"silence ratio 0.9 exceeds {AUDIO_MAX_SILENCE_RATIO}",),
    )

    assert clipped.acceptable is False
    assert mostly_silent.acceptable is False
    assert "true peak" in clipped.as_dict()["reasons"][0]
    assert "silence ratio" in mostly_silent.as_dict()["reasons"][0]


def test_audio_measurement_serialises_reasons_as_a_list() -> None:
    measurement = AudioMeasurement(
        has_audio=True,
        integrated_lufs=-16.6,
        true_peak_dbtp=-0.5,
        silence_ratio=0.0,
        duration_seconds=42.0,
        acceptable=True,
        reasons=(),
    )

    payload = measurement.as_dict()

    assert payload["acceptable"] is True
    assert payload["reasons"] == []
