# Video Analysis Pipeline

**Phase 8** — Extract video information, identify key moments, generate edit plans.

## Overview

The analysis pipeline processes a video to:

1. **Extract metadata** — Duration, resolution, codec, bitrate
2. **Identify moments** — Highlights, key events, engagement peaks
3. **Detect pacing issues** — Slow sections, dead air, loading screens
4. **Generate edit plan** — Concrete segments (KEEP, CUT, HIGHLIGHT, SHORT_CANDIDATE)

## Architecture

```
Video File
    ↓
FFprobe → Metadata (resolution, duration, codec)
    ↓
FFmpeg → Extract frames, audio
    ↓
AI Provider → Analyze content
    ↓
Edit Plan Service → Generate segments
    ↓
Database → Persist EditPlan, Analysis
```

## Components

### FFProbe Wrapper

Inspects video files for technical information.

```python
from src.infrastructure.video.ffprobe import FFProbeWrapper

result = FFProbeWrapper.probe_video("video.mp4")
# Returns: duration, resolution, fps, codec_video, codec_audio, bitrate, has_audio
```

### FFmpeg Processor

Extracts frames and audio from videos.

```python
from src.infrastructure.video.ffmpeg_processor import FFMpegProcessor

# Extract frames every 5 seconds
frames = FFMpegProcessor.extract_frames(
    input_file="video.mp4",
    output_dir="./frames",
    interval_seconds=5.0,
    max_frames=100,
)

# Extract audio track
audio = FFMpegProcessor.extract_audio(
    input_file="video.mp4",
    output_file="audio.wav",
)
```

### AI Provider Port

Abstract interface for video analysis.

```python
from src.application.ports.ai_provider import AiProvider, VideoAnalysisResult

provider: AiProvider = ...

result = await provider.analyze_video(
    transcript="...",
    metadata={"title": "...", "game": "..."},
    frames_analysis={"frame_count": 100},
)

# Returns VideoAnalysisResult with:
# - key_moments: List of identified highlights
# - pacing_issues: Sections that are too slow
# - engagement_score: Overall engagement rating (0-100)
# - recommendations: Suggestions for improvement
```

### Mock AI Provider

Development implementation using keyword matching.

```python
from src.infrastructure.ai.mock_ai_provider import MockAiProvider

provider = MockAiProvider()
result = await provider.analyze_video(transcript, metadata)
```

Searches for keywords like "kill", "explosion", "funny" to identify moments.

For production, replace with real AI provider calling external API.

### Video Analysis Service

Converts AI analysis into concrete edit plan.

```python
from src.domain.services.video_analysis_service import VideoAnalysisService

edit_plan = VideoAnalysisService.create_edit_plan_from_analysis(
    video_id=uuid4(),
    analysis=analysis_result,
    video_duration_seconds=3600.0,
)

# Returns EditPlan with segments:
# - KEEP: Sections to include
# - CUT: Sections to remove
# - HIGHLIGHT: Key moments (with 10s context)
# - SHORT_CANDIDATE: Suitable for YouTube Shorts
```

### Analyze Video Use Case

Orchestrates the complete analysis workflow.

```python
from src.application.use_cases.video.analyze_video import AnalyzeVideoUseCase

use_case = AnalyzeVideoUseCase(
    video_repo=video_repo,
    analysis_repo=analysis_repo,
    ai_provider=ai_provider,
)

result = await use_case.execute(video_id)
# Returns: {
#   "status": "success",
#   "engagement_score": 75.2,
#   "key_moments": 5,
#   "pacing_issues": 2,
#   "segments_generated": 12,
#   "compression_ratio": 0.8,  # 20% can be cut
# }
```

## Analysis Pipeline

### Step 1: Probe Video

Use FFprobe to extract technical metadata:
- Duration
- Resolution
- Frame rate
- Audio codec
- Bitrate

### Step 2: Extract Assets

Extract frames and audio for analysis:
- Frames every 5 seconds (can be sampled by AI for visual analysis)
- Audio track (for future speech-to-text transcription)

### Step 3: AI Analysis

Send to AI provider:
- Transcript (from speech-to-text, currently placeholder)
- Metadata (title, description, game)
- Frame analysis results

AI identifies:
- Key moments with confidence scores
- Pacing issues with severity ratings
- Engagement metrics
- Improvement recommendations

### Step 4: Generate Edit Plan

Convert analysis to actionable segments:

**KEEP** segments:
- Sections without identified issues
- Default behavior

**CUT** segments:
- Identified pacing issues
- Dead air, loading screens, excessive waiting
- Severity determines priority

**HIGHLIGHT** segments:
- Key moments with 10-second context window
- High-confidence kills, explosions, surprises

**SHORT_CANDIDATE** segments:
- Moments suitable for YouTube Shorts (15-60s)
- Self-contained, engaging moments
- Can be exported separately

### Step 5: Persist Results

Save to database:
- EditPlan with all segments
- VideoAnalysis with scores and recommendations
- Video status updated to "analyzed"

## Usage

### CLI Command

```bash
# Queue analysis for a video
make analyze VIDEO_ID=<youtube-video-id>
```

This dispatches to Dramatiq worker for async processing.

### Async Processing

```bash
# Run worker
docker compose exec worker bash
python -m dramatiq src.interfaces.cli.workers --processes 1 --threads 4

# View logs
make logs-worker
```

### Programmatic

```python
from uuid import UUID
from src.application.use_cases.video.analyze_video import AnalyzeVideoUseCase

use_case = AnalyzeVideoUseCase(video_repo, analysis_repo, ai_provider)
result = await use_case.execute(UUID("12345..."))
```

## Edit Plan Structure

```python
from src.domain.entities.edit_plan import EditPlan, EditSegment, SegmentType

# Each segment represents a continuous video section
segment = EditSegment(
    start=Timestamp(0),           # Start time in milliseconds
    end=Timestamp(5000),          # End time in milliseconds
    segment_type=SegmentType.KEEP,  # KEEP, CUT, HIGHLIGHT, SHORT_CANDIDATE
    reason="automatic analysis",  # Why this classification
)

# Edit plan contains ordered segments
plan = EditPlan(
    video_id=uuid4(),
    segments=[segment1, segment2, ...],
)

# Calculate impact
keep_duration = plan.total_keep_duration()  # Time to preserve
cut_duration = plan.total_cut_duration()    # Time to remove
compression_ratio = 1 - (cut_duration / total_duration)
```

## Extending with Real AI

Replace MockAiProvider with real provider:

```python
# src/infrastructure/ai/openai_provider.py
from openai import OpenAI

class OpenAiProvider:
    def __init__(self, api_key: str):
        self.client = OpenAI(api_key=api_key)

    async def analyze_video(self, transcript, metadata, frames_analysis=None):
        # Send to GPT for analysis
        # Parse response into VideoAnalysisResult
        # Return result
```

Then swap in configuration:

```python
# In use case initialization
if ai_provider_type == "openai":
    ai_provider = OpenAiProvider(api_key)
else:
    ai_provider = MockAiProvider()
```

## Next Steps

Phase 9 — SEO Engine:
- Generate titles, descriptions, tags
- Keyword research
- Competition analysis

Phase 10 — Edit Plan:
- Refine segments with visual feedback
- Manual override capability
- Version tracking

Phase 11 — Thumbnails:
- Generate candidates from key frames
- Score and select best
- Export for upload

Phase 12 — Shorts:
- Render short-form videos
- Apply graphics and effects
- Export for platform publishing
