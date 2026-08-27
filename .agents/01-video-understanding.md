# WS01 — Video Understanding

## Missão
Analisar qualquer vídeo local sem depender de metadata útil (filename não é verdade; game não tem default).

## Output: VideoUnderstandingResult
content_identity, summary, duration, source_resolution, analysis_resolution, proxy_used, timeline_coverage, transcript, scenes, key_moments, action_moments, social_interactions, funny_moments, tactical_dialogue, tension_moments, payoff_moments, low_value_moments.

Cada evento: start_seconds, end_seconds, type, description, confidence, evidence_sources.

## Regras
- Analisar toda a timeline, não apenas os primeiros 5s×100 frames.
- `FrameSample` carrega `path` e `timestamp_seconds` reais (nunca `duration/len(frames)`).
- 4K pode usar proxy 720p para análise; source original permanece intacto.
- Transcript preserva timestamps reais.

## Ownership
- `src/application/services/local_content_analysis.py`
- `src/infrastructure/ai/local_visual_provider.py`
- `src/infrastructure/ai/claude_vision_provider.py`
- `src/infrastructure/audio/whisper_transcription_service.py`
- Frame extraction em `src/infrastructure/video/` (não tocar render final — propriedade do WS02).

## Testes obrigatórios
long duration sampling; timeline coverage ≥95%; timestamps monotônicos; timestamp preservation; 4K proxy; 4K source preserved; short video regression; transcript timestamps.

## Done
`READY_FOR_INTEGRATION` somente após testes PASS.
