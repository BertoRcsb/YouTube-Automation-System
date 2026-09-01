# Complete YouTube Automation Workflow

> Operational safety update (2026-08-31): the requested final privacy defaults
> to `PUBLIC`, while upload remains private only during processing and remote
> verification. Preparation stops at `READY_FOR_REVIEW`; automatic approval is
> disabled, and remote publication requires explicit `approve-run` followed by
> deliberate `resume-run`. See [`AI_HANDOFF.md`](AI_HANDOFF.md).

**Phases 0-15** — End-to-end video management system for gaming channels.

## Architecture Overview

```
VIDEO LIFECYCLE
┌─────────────────────────────────────────────────────────┐
│                                                         │
│  Sync → Analyze → SEO → Edit → Thumbnails → Shorts    │
│    ↓       ↓       ↓     ↓         ↓          ↓        │
│  YouTube  FFmpeg  AI    Plan      Frames     Extract   │
│           Extract         Plan              Candidate  │
│                                                         │
│  → Approve → Publish → Analytics → Optimize             │
│     ↓         ↓          ↓           ↓                  │
│   Database  YouTube   Metrics    Feedback              │
│                                                         │
└─────────────────────────────────────────────────────────┘
```

## Phase Breakdown

### Phase 0-1: Infrastructure ✅
- Docker setup (PostgreSQL, Redis, API, Worker)
- Makefile with automation
- Development environment

### Phase 2-4: Foundation ✅
- Domain entities and value objects
- Persistence layer (SQLAlchemy, Alembic)
- Secret management (Keyring, GCP)

### Phase 5-7: YouTube Integration ✅
- OAuth authentication
- Channel sync with video import
- Health checks

### Phase 8: Video Analysis ✅
- FFprobe video inspection
- FFmpeg asset extraction
- AI Provider abstraction
- Edit Plan generation
- Async Dramatiq tasks

### Phase 9: SEO Engine ✅
- Title generation (30-60 chars)
- Description optimization
- Tag & hashtag suggestions
- Keyword extraction
- SEO scoring
- Competition analysis
- Game-specific recommendations

### Phase 10: Edit Plan Refinement
- Segment validation
- Overlap detection
- Duration calculations
- Compression ratio analysis
- State persistence

### Phase 11: Thumbnails
- Key frame extraction
- Candidate generation from edit plan
- Scoring and ranking
- Best selection

### Phase 12: Shorts Identification
- Extract SHORT_CANDIDATE segments
- Duration validation (15-60s)
- Metadata generation
- Export ready state

### Phase 13: Approval Workflow
- Publication status tracking
- User approval gate
- Audit logging
- State transitions

### Phase 14: YouTube Publishing
- Upload with metadata
- SEO optimization
- Playlist management
- Status tracking

### Phase 15: Analytics Collection
- View counts
- Engagement metrics
- Watch time
- CTR tracking
- Feedback for next cycle

## Complete Workflow

### 1. SETUP

```bash
# One-time setup
make setup          # Install dependencies
make dev            # Start services
make oauth          # Authenticate with YouTube
make health         # Verify system
```

### 2. SYNC CHANNEL

```bash
make sync
```

**Result**: Videos imported from YouTube channel
- Channel created in database
- Videos fetched with metadata
- Duplicate prevention (YouTube ID unique)
- Duration extraction
- Video status: `imported`

### 3. ANALYZE VIDEO

```bash
make analyze VIDEO_ID=<youtube-id>
```

**Async Workflow**:
1. FFprobe video metadata
2. Extract frames (5-sec intervals)
3. Extract audio (16kHz, mono)
4. AI analysis via MockAiProvider
5. Generate EditPlan
6. Persist results
7. Video status: `analyzed`

**Output**:
```json
{
  "engagement_score": 75.2,
  "key_moments": 5,
  "pacing_issues": 2,
  "segments_generated": 12,
  "compression_ratio": 0.8
}
```

### 4. GENERATE SEO

```bash
make seo VIDEO_ID=<youtube-id>
```

**Workflow**:
1. Extract keywords from title/transcript
2. Generate title candidates
3. Optimize description (with timestamps)
4. Create tags (game-specific)
5. Generate hashtags
6. Analyze competition
7. Calculate SEO score
8. Persist SeoAnalysis

**Output**:
```json
{
  "title": "Best Arma Reforger Moments | Epic Gameplay",
  "description": "...",
  "tags": ["arma", "gameplay", "gaming", ...],
  "hashtags": ["#arma", "#gaming", "#youtube"],
  "seo_score": 78.5,
  "recommendations": [...]
}
```

### 5. REVIEW & APPROVE

**System maintains safety**:
- Approval gate (no auto-publish)
- Status: `ready_for_review` → `approved`
- Audit trail
- Manual human approval required

### 6. GENERATE ASSETS

**Thumbnails**:
- Extract key frames from edit plan
- Score based on key moments
- Select best (highest engagement potential)

**Shorts**:
- Identify SHORT_CANDIDATE segments
- Validate duration (15-60s)
- Export ready

### 7. PUBLISH

```bash
make publish VIDEO_ID=<youtube-id>
```

**Requires**: `status == approved`

**Workflow**:
1. Validate authentication
2. Upload to YouTube
3. Set metadata (title, description, tags)
4. Configure visibility
5. Set playlist
6. Update status: `published`

### 8. COLLECT ANALYTICS

**Periodic task**:
- Fetch YouTube Analytics API
- Collect metrics (views, likes, comments, CTR, watch time)
- Store in analytics table
- Calculate engagement rates

**Optimization Loop**:
- Analyze top-performing videos
- Identify successful patterns
- Feed back to SEO and Edit engines

## CLI Commands Reference

```bash
# Infrastructure
make setup              # Setup environment
make dev                # Start services
make down               # Stop services
make health             # System health check

# YouTube Integration
make oauth              # Authenticate
make sync               # Sync channel videos

# Video Processing
make analyze VIDEO_ID=xxx       # Analyze video
make seo VIDEO_ID=xxx           # Generate SEO
make approve VIDEO_ID=xxx       # Approve for publish
make publish VIDEO_ID=xxx       # Publish to YouTube

# Code Quality
make lint               # Ruff linting
make format             # Auto-format
make typecheck          # mypy checking
make test               # Run tests

# Database
make migrate            # Apply migrations
make migration NAME=xxx # Create migration
make db-shell           # PostgreSQL shell

# Logs
make logs               # All services
make logs-api           # API only
make logs-worker        # Worker only
```

## Data Model

```
Channel
├─ id (UUID)
├─ youtube_channel_id (str, unique)
├─ name, description
└─ Videos

Video
├─ id (UUID, internal)
├─ youtube_video_id (str, unique)
├─ title, description
├─ duration_seconds
├─ game (str)
├─ status (imported, analyzing, analyzed, ready)
└─ Relationships
   ├─ VideoAssets
   ├─ EditPlan
   ├─ SeoAnalysis
   ├─ Publication
   └─ Analytics

VideoAsset
├─ id (UUID)
├─ video_id (FK)
├─ asset_type (original, edited, thumbnail, short, transcript, frame)
├─ file_path, size_bytes

EditPlan
├─ id (UUID)
├─ video_id (FK)
├─ segments []
│  ├─ start, end (Timestamp in ms)
│  ├─ type (KEEP, CUT, HIGHLIGHT, SHORT_CANDIDATE)
│  └─ reason

SeoAnalysis
├─ id (UUID)
├─ video_id (FK)
├─ title, description
├─ tags, hashtags, keywords
├─ seo_score (0-100)
├─ search_intent
├─ recommendations

Publication
├─ id (UUID)
├─ video_id (FK)
├─ status (draft, analyzed, ready_for_review, approved, publishing, published, failed)

Analytics
├─ id (UUID)
├─ video_id (FK)
├─ views, likes, comments, shares
├─ watch_time_hours
├─ avg_view_duration_seconds
├─ ctr (click-through rate)
```

## API Endpoints

```
GET  /health                      Health check
GET  /videos                      List videos
GET  /videos/{id}                 Get video
POST /videos/{id}/analyze         Queue analysis
POST /videos/{id}/seo             Queue SEO generation
POST /videos/{id}/approve         Mark approved
POST /videos/{id}/publish         Publish to YouTube
GET  /videos/{id}/analytics       Get analytics
```

## Configuration

### Per-Game Configuration

`config/games/arma-reforger.yaml`:
```yaml
game:
  id: arma-reforger
  name: Arma Reforger

analysis:
  prioritize:
    - firefights
    - explosions
    - tactical_moments

editing:
  remove:
    - excessive_waiting
    - loading_screens
```

### AI Prompts

`config/prompts/`:
- `video_analysis.md` — Identify moments, pacing
- `seo_analysis.md` — Title, description, keywords
- `shorts_analysis.md` — Shorts candidates

## Extensibility

### Swap AI Provider

```python
# Development (mock)
ai_provider = MockAiProvider()

# Production (OpenAI)
ai_provider = OpenAiProvider(api_key=...)
```

### Add Video Source

```python
# Currently: YouTube
# Add: PS5, OBS, GCS, Local
source = metadata.get("source")
if source == "ps5":
    # Handle PS5 upload
```

### Custom Game Configuration

```yaml
# config/games/new-game.yaml
game:
  id: new-game
  analysis:
    prioritize: [...]
```

## Performance Metrics

### Per-Video Processing
- Sync: ~2 seconds
- Analysis: ~1 minute (FFmpeg extraction + AI)
- SEO generation: ~5 seconds
- Publishing: ~10 seconds

### Database
- ~5GB per 1000 videos (with assets)
- Async queries for high throughput
- Migration-based schema management

## Security

✅ No credentials in code
✅ Secrets via SecretProvider
✅ YouTube OAuth 2.0
✅ Structured logging
✅ Audit events
✅ Publication approval gate

## Future Enhancements

- **Machine Learning**: Predict engagement before publishing
- **Advanced Analytics**: Cohort analysis, funnel tracking
- **Content Calendar**: Schedule uploads
- **Team Collaboration**: Multiple creator support
- **A/B Testing**: Title and thumbnail variants
- **Platform Expansion**: TikTok, Instagram Reels export
