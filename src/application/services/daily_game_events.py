"""Timestamped in-game event evidence from a local Qwen2.5-VL CPU model."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageStat

from src.application.services.daily_session_store import file_lock, read_json, write_json

_PROTOCOL = 1
_FRAME_COUNT = 6
_LABELS = {
    "combat": ("COMBAT", "Combate observado no jogo"),
    "explosion": ("EXPLOSION", "Explosão observada no jogo"),
    "rescue": ("RESCUE", "Resgate observado no jogo"),
    "advance": ("ADVANCE", "Avanço tático observado no jogo"),
    "death": ("DEATH", "Morte de jogador observada no jogo"),
    "walking": ("WALKING", "Deslocamento sem combate"),
    "menu": ("MENU", "Menu ou interface do jogo"),
    "game_master": ("GAME_MASTER", "Visualização do Game Master/editor"),
}
_EVIDENCE = {
    "combat": {"firing", "impact", "recoil"},
    "explosion": {"blast", "new_smoke", "debris"},
    "rescue": {"casualty", "assistance", "evacuation"},
    "advance": {"movement", "positioning", "formation"},
    "death": {"casualty", "ragdoll", "eliminated"},
    "walking": set(),
    "menu": set(),
    "game_master": set(),
}
_PROMPT = """Classify this 6-frame sequence of Arma Reforger gameplay.
Read panels left to right, top to bottom (frames 1 through 6).
Choose one label: combat, explosion, rescue, advance, death, walking, menu, game_master, unknown.
Combat requires visible firing, recoil or impacts; aiming alone is unknown.
Explosion requires a blast followed by new smoke or debris; existing dust alone is unknown.
Rescue requires a casualty and visible assistance or evacuation; standing near a person is unknown.
Advance requires tactical movement with positioning or formation; random walking is walking.
Death requires a casualty with ragdoll or elimination; standing still is unknown.
Menu and Game Master/editor overlays are controls, even with combat imagery.
Use only observations actually visible in the numbered frames.
Output one JSON object and nothing else, with keys label and observations.
Each observation has keys frame (number 1 to 6) and cue.
Cues: firing, impact, recoil, blast, new_smoke, debris, casualty, assistance, evacuation, movement, positioning, formation, ragdoll, eliminated.
For walking, menu, game_master and unknown use an empty observations list."""


@dataclass(frozen=True)
class QwenCpu:
    binary: Path
    model: Path
    projector: Path

    @classmethod
    def from_environment(cls) -> QwenCpu | None:
        """Capability detection: return engine if binary and model files are available.
        Return None if any are missing or if explicitly disabled via DAILY_GAME_EVENT_PROVIDER=disabled."""
        if os.getenv("DAILY_GAME_EVENT_PROVIDER", "").strip().lower() == "disabled":
            return None
        binary = shutil.which(os.getenv("DAILY_QWEN_BIN", "llama-mtmd-cli"))
        model = Path(os.getenv("DAILY_QWEN_MODEL", "")).expanduser()
        projector = Path(os.getenv("DAILY_QWEN_MMPROJ", "")).expanduser()
        if not binary or not model.is_file() or not projector.is_file():
            return None
        return cls(Path(binary).resolve(), model.resolve(), projector.resolve())

    def identity(self) -> list[tuple[str, int, int]]:
        return [
            (str(p), p.stat().st_size, p.stat().st_mtime_ns)
            for p in (self.binary, self.model, self.projector)
        ]

    def classify(self, image: Path, *, retry: bool = True) -> dict:
        """Classify a frame sheet. Catches subprocess errors; returns fallback on timeout/OSError."""
        try:
            result = subprocess.run(
                [
                    str(self.binary),
                    "-m",
                    str(self.model),
                    "--mmproj",
                    str(self.projector),
                    "-ngl",
                    "0",
                    "--no-mmproj-offload",
                    "-t",
                    "4",
                    "-c",
                    "4096",
                    "--temp",
                    "0",
                    "-n",
                    "400",
                    "--log-colors",
                    "off",
                    "--image",
                    str(image),
                    "-p",
                    _PROMPT,
                ],
                capture_output=True,
                text=True,
                timeout=150,
            )
        except (subprocess.TimeoutExpired, OSError):
            return {"label": "unknown", "observations": []}
        payload = self._parse_response(result.stdout + "\n" + result.stderr)
        if payload is not None:
            return payload
        # First parse failed; retry with stricter but complete prompt if retries allowed.
        if retry:
            stricter_prompt = (
                "Output valid JSON only. Keys: label (string), observations (array). "
                'Each observation: {"frame": N (1-6), "cue": string}. '
                "Valid cues: firing, impact, recoil, blast, new_smoke, debris, casualty, "
                "assistance, evacuation, movement, positioning, formation, ragdoll, eliminated. "
                "No prose or explanation."
            )
            try:
                result = subprocess.run(
                    [
                        str(self.binary),
                        "-m",
                        str(self.model),
                        "--mmproj",
                        str(self.projector),
                        "-ngl",
                        "0",
                        "--no-mmproj-offload",
                        "-t",
                        "4",
                        "-c",
                        "4096",
                        "--temp",
                        "0",
                        "-n",
                        "400",
                        "--log-colors",
                        "off",
                        "--image",
                        str(image),
                        "-p",
                        stricter_prompt,
                    ],
                    capture_output=True,
                    text=True,
                    timeout=150,
                )
            except (subprocess.TimeoutExpired, OSError):
                return {"label": "unknown", "observations": []}
            payload = self._parse_response(result.stdout + "\n" + result.stderr)
            if payload is not None:
                return payload
        # Still failed; return structured unparsed result.
        return {"label": "unknown", "observations": []}

    def _parse_response(self, output: str) -> dict | None:
        """Parse JSON from model output; handle fenced blocks, prose, truncation. Returns None if parsing fails."""
        decoder = json.JSONDecoder()
        # First try to find ```json fenced block.
        fenced_match = re.search(r"```json\s*(\{.*?\})\s*```", output, re.DOTALL)
        if fenced_match:
            try:
                payload = json.loads(fenced_match.group(1))
                if isinstance(payload, dict) and "label" in payload:
                    if "observations" not in payload:
                        payload["observations"] = []
                    return payload
            except (ValueError, AttributeError):
                pass
        # Then search for any { ... } object in the output.
        for match in re.finditer(r"\{", output):
            try:
                payload, _ = decoder.raw_decode(output, match.start())
            except (ValueError, json.JSONDecodeError):
                continue
            if isinstance(payload, dict) and "label" in payload:
                # Tolerate missing observations.
                if "observations" not in payload:
                    payload["observations"] = []
                return payload
        return None


def _frame(source: Path, timestamp: float) -> Image.Image:
    result = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-ss",
            f"{timestamp:.3f}",
            "-i",
            str(source),
            "-an",
            "-frames:v",
            "1",
            "-vf",
            "scale=448:252:force_original_aspect_ratio=decrease",
            "-c:v",
            "png",
            "-threads",
            "1",
            "-f",
            "image2pipe",
            "pipe:1",
        ],
        check=True,
        capture_output=True,
        timeout=25,
    )
    with Image.open(io.BytesIO(result.stdout)) as image:
        return image.convert("RGB")


def _corroborate(
    prediction: dict, *, times: list[float], motion: float, audio: float | None
) -> dict:
    label = prediction.get("label")
    if not isinstance(label, str):
        label = "unknown"
    report = {
        "model_label": label,
        "status": "AUDIOVISUAL_ACTIVITY",
        "motion_delta": motion,
        "audio_rms_db": audio,
        "frame_timestamps": times,
    }
    raw_observations = prediction.get("observations")
    if label not in _LABELS or not isinstance(raw_observations, list):
        return {**report, "reason": "no supported event with frame observations"}
    # Negative labels (walking, menu, game_master) don't require corroboration; just emit them.
    if label in {"walking", "menu", "game_master"}:
        kind, description = _LABELS[label]
        return {
            **report,
            "status": "CORROBORATED",
            "event": {
                "timestamp": times[0],
                "frame_timestamp": times[0],
                "moment_type": kind,
                "description": description,
                "provider": "qwen2.5-vl-3b-cpu",
                "observations": [],
                "audio_rms_db": audio,
                "motion_delta": motion,
            },
        }
    observations = [
        {"frame": item["frame"], "cue": item["cue"], "timestamp": times[item["frame"] - 1]}
        for item in raw_observations
        if isinstance(item, dict)
        and type(item.get("frame")) is int
        and 1 <= item["frame"] <= len(times)
        and isinstance(item.get("cue"), str)
        and item["cue"] in _EVIDENCE[label]
    ]
    report["observations"] = observations
    sustained = len({item["frame"] for item in observations}) >= 2
    cues = {item["cue"] for item in observations}
    if label == "combat":
        # Game audio may corroborate combat, but speech is never required.
        supported = bool(cues & {"firing", "impact"}) and (
            motion >= 4 or (audio is not None and audio >= -35)
        )
    elif label == "explosion":
        supported = (
            "blast" in cues
            and bool(cues & {"new_smoke", "debris"})
            and (motion >= 5 or (audio is not None and audio >= -35))
        )
    elif label == "rescue":
        supported = "casualty" in cues and bool(cues & {"assistance", "evacuation"})
    elif label == "advance":
        supported = bool(cues & {"movement", "positioning", "formation"}) and motion >= 3
    elif label == "death":
        supported = "casualty" in cues and bool(cues & {"ragdoll", "eliminated"})
    else:
        supported = False
    if not sustained or not supported:
        return {**report, "reason": "insufficient corroborating evidence"}
    timestamp = min(item["timestamp"] for item in observations)
    kind, description = _LABELS[label]
    return {
        **report,
        "status": "CORROBORATED",
        "event": {
            "timestamp": timestamp,
            "frame_timestamp": timestamp,
            "moment_type": kind,
            "description": description,
            "provider": "qwen2.5-vl-3b-cpu",
            "observations": observations,
            "audio_rms_db": audio,
            "motion_delta": motion,
        },
    }


def inspect_game_window(
    source: Path,
    engine: QwenCpu,
    *,
    start: float,
    end: float,
    audio: float | None,
) -> dict:
    """Sample one short window. No rendered media or recording leaves the machine."""
    if not 0 <= start < end or end - start > 15:
        raise ValueError("event analysis requires a positive window of at most 15 seconds")
    times = [round(start + (end - start) * i / _FRAME_COUNT, 3) for i in range(_FRAME_COUNT)]
    if len(set(times)) != _FRAME_COUNT:
        raise ValueError("event window too short for distinct frame timestamps")
    with tempfile.TemporaryDirectory(prefix="daily-qwen-") as directory:
        sheet_path = Path(directory) / "frames.png"
        sheet = Image.new("RGB", (896, 828))
        draw = ImageDraw.Draw(sheet)
        prior = None
        deltas = []
        for index, timestamp in enumerate(times):
            frame = _frame(source, timestamp)
            x, y = (index % 2) * 448, (index // 2) * 276
            draw.text((x + 8, y + 5), f"{index + 1}   {timestamp:.3f} s", fill="white")
            sheet.paste(frame, (x + (448 - frame.width) // 2, y + 24))
            gray = frame.convert("L").resize((112, 63))
            if prior is not None:
                deltas.append(ImageStat.Stat(ImageChops.difference(prior, gray)).mean[0])
            prior = gray
        sheet.save(sheet_path)
        digest = hashlib.sha256(sheet_path.read_bytes()).hexdigest()
        prediction = engine.classify(sheet_path)
    return {
        **_corroborate(prediction, times=times, motion=round(max(deltas), 2), audio=audio),
        "start": start,
        "end": end,
        "frame_sheet_sha256": digest,
    }


def analyze_game_events(source: dict, analysis: dict, work_dir: Path, context: dict) -> dict:
    """Run at most six independent windows per source, after deterministic analysis.
    Per-window caching: reuse windows that succeeded, retry only windows that failed.
    Worst-case: 6 windows × 2 calls (retry) × 150 s timeout ≈ 30 minutes of CPU inference.
    Never raises; returns UNAVAILABLE quietly if engine is unavailable."""
    try:
        engine = QwenCpu.from_environment()
    except Exception:
        # Catch all exceptions from capability detection; treat as unavailable.
        return {"status": "UNAVAILABLE", "windows": []}
    if engine is None:
        # Engine not available; silently return unavailable.
        return {"status": "UNAVAILABLE", "windows": []}
    try:
        cache_file = work_dir / "analysis" / source["sha256"] / "qwen-game-events.json"
        identity_list = [list(entry) for entry in engine.identity()]
        windows = sorted(
            analysis.get("activity_windows", []),
            key=lambda row: (row.get("crest_db", 0), row.get("activity_score", 0)),
            reverse=True,
        )
        # Spread the first six reviews over the recording. On a tie, a loud
        # opening can otherwise consume the entire inference budget.
        duration = float(
            source.get("duration_seconds") or max((row["end"] for row in windows), default=1)
        )
        sectors: dict[int, list[dict]] = {}
        for row in windows:
            if row["end"] - row["start"] >= 2:
                sectors.setdefault(min(5, int(row["start"] * 6 / duration)), []).append(row)
        selected: list[dict] = []
        for rank in range(max((len(group) for group in sectors.values()), default=0)):
            for group in sectors.values():
                if rank < len(group) and all(
                    abs(group[rank]["start"] - other["start"]) >= 15 for other in selected
                ):
                    selected.append(group[rank])
            if len(selected) >= 18:
                break

        # Load per-window cache.
        window_cache: dict = {}
        with file_lock(cache_file.with_suffix(".lock")):
            try:
                cached_report = read_json(cache_file)
                if (
                    cached_report.get("identity") == identity_list
                    and cached_report.get("source_sha256") == source["sha256"]
                ):
                    window_cache = cached_report.get("window_results", {})
            except (OSError, ValueError):
                pass

            results: list[dict] = []
            for row in selected[:18]:
                if (
                    len(results) >= 6
                    and sum(
                        r.get("event", {}).get("moment_type") in {"COMBAT", "DEATH", "EXPLOSION"}
                        for r in results
                    )
                    >= 3
                ):
                    break
                window_key = f"{row['start']:.3f}-{row['end']:.3f}"
                # Reuse cached result only if it succeeded (no error field).
                if window_key in window_cache and "error" not in window_cache[window_key]:
                    results.append(window_cache[window_key])
                else:
                    # Analyze this window (retry if previously failed).
                    try:
                        result = inspect_game_window(
                            Path(source["path"]),
                            engine,
                            start=row["start"],
                            end=row["end"],
                            audio=row.get("audio_rms_db"),
                        )
                    except (OSError, subprocess.SubprocessError, ValueError) as exc:
                        result = {
                            **row,
                            "status": "AUDIOVISUAL_ACTIVITY",
                            "error": type(exc).__name__,
                        }
                    window_cache[window_key] = result
                    results.append(result)

            # Write merged cache back.
            report = {
                "protocol": _PROTOCOL,
                "identity": identity_list,
                "source_sha256": source["sha256"],
                "window_results": window_cache,
                "status": "PARTIAL" if any(r.get("error") for r in results) else "ANALYZED",
                "windows": results,
            }
            write_json(cache_file, report)
        return report
    except Exception:
        # Any other exception during analysis; return unavailable without raising.
        return {"status": "UNAVAILABLE", "windows": []}
