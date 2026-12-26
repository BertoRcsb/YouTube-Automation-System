import json
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from src.application.services.daily_game_events import QwenCpu, _corroborate

_TIMES = [5.0, 6.0, 7.0, 8.0, 9.0, 10.0]


@pytest.mark.parametrize(
    ("label", "cues", "motion", "audio", "accepted"),
    [
        ("combat", ["firing", "recoil"], 8, None, True),
        ("combat", ["recoil", "recoil"], 15, -20, False),
        ("explosion", ["blast", "new_smoke"], 2, -20, True),
        ("explosion", ["blast", "new_smoke"], 0.5, None, False),
        ("rescue", ["casualty", "assistance"], 2, None, True),
        ("rescue", ["casualty", "casualty"], 9, -20, False),
        # Negative labels are always emitted without corroboration requirements.
        ("walking", ["firing", "impact"], 20, -15, True),
        ("menu", ["blast", "debris"], 20, -15, True),
        ("game_master", ["casualty", "assistance"], 20, -15, True),
    ],
)
def test_game_events_require_specific_corroboration(label, cues, motion, audio, accepted):
    report = _corroborate(
        {
            "label": label,
            "observations": [{"frame": i, "cue": cue} for i, cue in enumerate(cues, 1)],
        },
        times=_TIMES,
        motion=motion,
        audio=audio,
    )
    assert (report["status"] == "CORROBORATED") is accepted
    if accepted:
        assert report["event"]["frame_timestamp"] == _TIMES[0]
        # Negative labels have empty observations; positive labels have the cues.
        if label in {"walking", "menu", "game_master"}:
            assert report["event"]["observations"] == []
        else:
            assert len(report["event"]["observations"]) >= 1
    else:
        assert "event" not in report


def test_model_cannot_supply_its_own_timestamps_or_reuse_one_frame():
    report = _corroborate(
        {
            "label": "explosion",
            "observations": [
                {"frame": 1, "cue": "blast", "timestamp": 100_000},
                {"frame": 1, "cue": "debris"},
                {"frame": 99, "cue": "new_smoke"},
            ],
        },
        times=_TIMES,
        motion=20,
        audio=-15,
    )
    assert report["status"] == "AUDIOVISUAL_ACTIVITY"
    assert [row["timestamp"] for row in report["observations"]] == [5.0, 5.0]


class TestQwenClassify:
    """Test classify() robustness: never raise, handle edge cases."""

    def _make_engine(self):
        """Create a mock QwenCpu engine for testing."""
        return QwenCpu(
            binary=Path("/fake/bin"),
            model=Path("/fake/model"),
            projector=Path("/fake/proj"),
        )

    def test_classify_clean_json(self):
        """Clean JSON object is parsed correctly."""
        engine = self._make_engine()
        payload = {"label": "combat", "observations": [{"frame": 1, "cue": "firing"}]}
        output = json.dumps(payload)
        result = engine._parse_response(output)
        assert result == payload

    def test_classify_json_with_fenced_block(self):
        """JSON in ```json fenced block is extracted."""
        engine = self._make_engine()
        payload = {"label": "explosion", "observations": []}
        output = f"Some text before\n```json\n{json.dumps(payload)}\n```\nSome text after"
        result = engine._parse_response(output)
        assert result == payload

    def test_classify_json_with_surrounding_prose(self):
        """JSON surrounded by prose is extracted."""
        engine = self._make_engine()
        payload = {"label": "rescue", "observations": [{"frame": 2, "cue": "casualty"}]}
        output = f"The model says: {json.dumps(payload)} and that's it."
        result = engine._parse_response(output)
        assert result == payload

    def test_classify_json_missing_observations(self):
        """JSON without observations field gets empty list fallback."""
        engine = self._make_engine()
        output = '{"label": "walking"}'
        result = engine._parse_response(output)
        assert result == {"label": "walking", "observations": []}

    def test_classify_truncated_json(self):
        """Truncated JSON is skipped; next valid JSON is found."""
        engine = self._make_engine()
        truncated = '{"label": "menu", "observations": [{"frame": 1}'  # Unclosed
        payload2 = {"label": "advance", "observations": []}
        output = f"{truncated}\n{json.dumps(payload2)}"
        result = engine._parse_response(output)
        # Truncated one fails, valid one succeeds.
        assert result == payload2

    def test_classify_multiple_json_objects(self):
        """First valid JSON object (with label) is returned."""
        engine = self._make_engine()
        payload1 = {"other_field": "data"}  # Missing label; skipped.
        payload2 = {"label": "combat", "observations": []}
        output = f"{json.dumps(payload1)}\n{json.dumps(payload2)}"
        result = engine._parse_response(output)
        assert result == payload2

    def test_classify_total_garbage(self):
        """Garbage with no valid JSON returns None."""
        engine = self._make_engine()
        output = "Total garbage no json here at all 123"
        result = engine._parse_response(output)
        assert result is None

    def test_classify_empty_string(self):
        """Empty string returns None."""
        engine = self._make_engine()
        result = engine._parse_response("")
        assert result is None

    @patch("subprocess.run")
    def test_classify_never_raises_on_first_response(self, mock_run):
        """classify() never raises; returns fallback for unparsed output."""
        engine = self._make_engine()
        mock_run.return_value = MagicMock(
            stdout="garbage output",
            stderr="error message",
        )
        result = engine.classify(Path("/fake/image.png"), retry=False)
        # Should not raise; should return fallback.
        assert isinstance(result, dict)
        assert result["label"] == "unknown"
        assert result["observations"] == []

    @patch("subprocess.run")
    def test_classify_retries_once_on_first_failure(self, mock_run):
        """classify() retries once when first response doesn't parse."""
        engine = self._make_engine()
        payload = {"label": "death", "observations": []}
        # First call: garbage; second call: valid JSON.
        mock_run.side_effect = [
            MagicMock(stdout="garbage", stderr="error"),
            MagicMock(stdout=json.dumps(payload), stderr=""),
        ]
        result = engine.classify(Path("/fake/image.png"), retry=True)
        assert result == payload
        assert mock_run.call_count == 2

    @patch("subprocess.run")
    def test_classify_no_retry_on_success(self, mock_run):
        """classify() doesn't retry if first response succeeds."""
        engine = self._make_engine()
        payload = {"label": "combat", "observations": []}
        mock_run.return_value = MagicMock(stdout=json.dumps(payload), stderr="")
        result = engine.classify(Path("/fake/image.png"), retry=True)
        assert result == payload
        assert mock_run.call_count == 1

    @patch("subprocess.run")
    def test_classify_catches_timeout_expired(self, mock_run):
        """classify() catches TimeoutExpired and returns fallback."""
        engine = self._make_engine()
        mock_run.side_effect = subprocess.TimeoutExpired("cmd", 150)
        result = engine.classify(Path("/fake/image.png"), retry=False)
        assert result == {"label": "unknown", "observations": []}

    @patch("subprocess.run")
    def test_classify_catches_os_error(self, mock_run):
        """classify() catches OSError and returns fallback."""
        engine = self._make_engine()
        mock_run.side_effect = OSError("File not found")
        result = engine.classify(Path("/fake/image.png"), retry=False)
        assert result == {"label": "unknown", "observations": []}


class TestQwenCapabilityDetection:
    """Test capability detection: return None when files missing, detect opt-out."""

    @patch("os.getenv")
    @patch("shutil.which")
    @patch("pathlib.Path.is_file")
    def test_from_environment_unavailable_when_binary_missing(
        self, mock_is_file, mock_which, mock_getenv
    ):
        """from_environment() returns None when binary is not found."""
        mock_getenv.return_value = ""
        mock_which.return_value = None
        result = QwenCpu.from_environment()
        assert result is None

    @patch("os.getenv")
    @patch("shutil.which")
    @patch("pathlib.Path.is_file")
    def test_from_environment_unavailable_when_model_missing(
        self, mock_is_file, mock_which, mock_getenv
    ):
        """from_environment() returns None when model file doesn't exist."""
        mock_getenv.side_effect = lambda key, default="": {
            "DAILY_QWEN_BIN": "llama-mtmd-cli",
            "DAILY_QWEN_MODEL": "/path/to/model",
            "DAILY_QWEN_MMPROJ": "/path/to/proj",
        }.get(key, default)
        mock_which.return_value = "/usr/bin/llama-mtmd-cli"
        mock_is_file.side_effect = [False, True]  # model missing, proj present
        result = QwenCpu.from_environment()
        assert result is None

    @patch("os.getenv")
    def test_from_environment_respects_opt_out(self, mock_getenv):
        """from_environment() returns None when DAILY_GAME_EVENT_PROVIDER=disabled."""
        mock_getenv.return_value = "disabled"
        result = QwenCpu.from_environment()
        assert result is None


class TestCorroborateNegativeLabels:
    """Test that negative labels (walking, menu, game_master) are emitted without corroboration."""

    def test_walking_emitted_without_observations(self):
        """Walking is emitted with empty observations."""
        report = _corroborate(
            {"label": "walking", "observations": []},
            times=_TIMES,
            motion=5,
            audio=-20,
        )
        assert report["status"] == "CORROBORATED"
        assert report["event"]["moment_type"] == "WALKING"
        assert report["event"]["observations"] == []

    def test_menu_emitted_without_observations(self):
        """Menu is emitted with empty observations."""
        report = _corroborate(
            {"label": "menu", "observations": []},
            times=_TIMES,
            motion=10,
            audio=-10,
        )
        assert report["status"] == "CORROBORATED"
        assert report["event"]["moment_type"] == "MENU"
        assert report["event"]["observations"] == []

    def test_game_master_emitted_without_observations(self):
        """Game master is emitted with empty observations."""
        report = _corroborate(
            {"label": "game_master", "observations": []},
            times=_TIMES,
            motion=15,
            audio=None,
        )
        assert report["status"] == "CORROBORATED"
        assert report["event"]["moment_type"] == "GAME_MASTER"
        assert report["event"]["observations"] == []


class TestCorroborateNewLabels:
    """Test that new labels (advance, death) are handled correctly."""

    def test_advance_requires_tactical_movement(self):
        """Advance requires movement/positioning/formation and motion >= 3."""
        # Valid: has tactical markers and sufficient motion
        report = _corroborate(
            {
                "label": "advance",
                "observations": [
                    {"frame": 1, "cue": "movement"},
                    {"frame": 3, "cue": "positioning"},
                ],
            },
            times=_TIMES,
            motion=5,
            audio=None,
        )
        assert report["status"] == "CORROBORATED"
        assert report["event"]["moment_type"] == "ADVANCE"

        # Invalid: insufficient motion
        report = _corroborate(
            {
                "label": "advance",
                "observations": [
                    {"frame": 1, "cue": "movement"},
                    {"frame": 3, "cue": "formation"},
                ],
            },
            times=_TIMES,
            motion=2,
            audio=None,
        )
        assert report["status"] == "AUDIOVISUAL_ACTIVITY"
        assert "event" not in report

    def test_death_requires_casualty_with_ragdoll_or_eliminated(self):
        """Death requires casualty AND (ragdoll or eliminated)."""
        # Valid: has casualty and ragdoll
        report = _corroborate(
            {
                "label": "death",
                "observations": [
                    {"frame": 2, "cue": "casualty"},
                    {"frame": 4, "cue": "ragdoll"},
                ],
            },
            times=_TIMES,
            motion=10,
            audio=None,
        )
        assert report["status"] == "CORROBORATED"
        assert report["event"]["moment_type"] == "DEATH"

        # Valid: has casualty and eliminated
        report = _corroborate(
            {
                "label": "death",
                "observations": [
                    {"frame": 1, "cue": "casualty"},
                    {"frame": 2, "cue": "eliminated"},
                ],
            },
            times=_TIMES,
            motion=5,
            audio=None,
        )
        assert report["status"] == "CORROBORATED"

        # Invalid: missing ragdoll/eliminated
        report = _corroborate(
            {
                "label": "death",
                "observations": [
                    {"frame": 1, "cue": "casualty"},
                    {"frame": 2, "cue": "casualty"},
                ],
            },
            times=_TIMES,
            motion=10,
            audio=None,
        )
        assert report["status"] == "AUDIOVISUAL_ACTIVITY"
        assert "event" not in report


class TestPerWindowCaching:
    """Test per-window caching: reuse success, retry failure."""

    def test_per_window_cache_reuses_success_retries_failure(self, tmp_path):
        """Per-window cache reuses successful window, retries failed window."""
        from src.application.services.daily_game_events import analyze_game_events

        # Create cache directory
        cache_dir = tmp_path / "analysis" / "abc123"
        cache_dir.mkdir(parents=True, exist_ok=True)

        source = {
            "path": "/fake/video.mp4",
            "sha256": "abc123",
        }
        analysis = {
            "activity_windows": [
                {"start": 10.0, "end": 20.0, "activity_score": 100, "audio_rms_db": -20},
                {"start": 50.0, "end": 60.0, "activity_score": 50, "audio_rms_db": -25},
            ],
        }

        # Mock engine and inspection
        successful_result = {
            "status": "CORROBORATED",
            "event": {"moment_type": "COMBAT"},
            "start": 10.0,
            "end": 20.0,
        }
        failed_result = {
            "status": "AUDIOVISUAL_ACTIVITY",
            "error": "TimeoutExpired",
            "start": 50.0,
            "end": 60.0,
        }

        with (
            patch(
                "src.application.services.daily_game_events.QwenCpu.from_environment"
            ) as mock_engine_cls,
            patch("src.application.services.daily_game_events.inspect_game_window") as mock_inspect,
        ):
            mock_engine = MagicMock()
            mock_engine.identity.return_value = [
                ("binary", 1000, 123),
                ("model", 2000, 456),
                ("proj", 3000, 789),
            ]
            mock_engine_cls.return_value = mock_engine

            # First run: window 1 succeeds, window 2 fails (raises OSError)
            mock_inspect.side_effect = [
                successful_result,
                OSError("Timeout"),
            ]
            result1 = analyze_game_events(source, analysis, tmp_path, {})
            assert result1["status"] == "PARTIAL"  # One window errored
            assert len(result1["windows"]) == 2
            assert result1["windows"][0]["status"] == "CORROBORATED"
            assert "error" in result1["windows"][1]
            call_count_after_first = mock_inspect.call_count

            # Second run: should reuse window 1 (not call inspect), retry window 2
            mock_inspect.side_effect = [failed_result]  # Only called once for window 2 retry
            result2 = analyze_game_events(source, analysis, tmp_path, {})
            assert result2["status"] == "PARTIAL"  # Still has error
            # Verify mock was called only once more (for window 2 retry, not window 1)
            assert mock_inspect.call_count == call_count_after_first + 1

            # Third run with window 2 now succeeding
            mock_inspect.side_effect = [successful_result]  # Window 2 now succeeds
            result3 = analyze_game_events(source, analysis, tmp_path, {})
            assert result3["status"] == "ANALYZED"  # All windows analyzed now
            assert all(
                w.get("status") in {"CORROBORATED", "AUDIOVISUAL_ACTIVITY"}
                for w in result3["windows"]
            )
            # Again, only one call for window 2 (window 1 reused from cache)
            assert mock_inspect.call_count == call_count_after_first + 2
