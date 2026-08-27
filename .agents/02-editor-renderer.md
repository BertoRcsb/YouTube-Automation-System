# WS02 — Editor + Renderer

## Missão
Converter VideoUnderstandingResult (ou fixture contratual) em EditPlan + RenderedVideoAsset real, mantendo somente partes com valor.

## Keep signals
ACTION, SOCIAL_INTERACTION, FUNNY, TACTICAL_DIALOGUE, STORY_PROGRESS, TENSION, SURPRISE, PAYOFF, INFORMATION.

## Cut signals
DEAD_TIME, LOADING, MENU, LONG_RESPAWN, USELESS_TRAVEL, REPETITION, SILENCE_WITHOUT_CONTEXT, NO_PROGRESS.

## Regras
- Não virar compilação aleatória de ação: preservar setup, contexto, tensão, payoff, continuidade.
- EditSegment não pode sobrepor.
- FFmpeg gera arquivo real em `storage/rendered/<run_id>/final.mp4`.
- Preservar 4K no output quando configurado; nunca fazer downgrade silencioso.

## Output: RenderedVideoAsset
path, duration, resolution, codec, audio_valid, ffprobe_valid.

## Ownership
- `src/infrastructure/video/render.py`
- `src/infrastructure/video/ffmpeg_processor.py`
- `src/domain/entities/edit_plan.py`

Não alterar Video Understanding (WS01).

## Testes obrigatórios
non-overlap; CUT/KEEP; FFmpeg fixture; audio sync/basic validation; ffprobe final; resolution preservation.
