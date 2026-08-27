# ERROR BACKLOG

Formato obrigatório por problema:

```
ERROR_ID: ERR-<WORKSTREAM>-<NNN>
WORKSTREAM:
SEVERITY: LOW / MEDIUM / HIGH / BLOCKER
CLASS: CODE / CONTRACT / ENVIRONMENT / EXTERNAL / AUTH / DEPENDENCY / UNKNOWN
FILE:
COMMAND:
EXACT_ERROR:
REPRODUCTION:
OBSERVED_EVIDENCE:
EXPECTED_BEHAVIOR:
IMPACT:
BLOCKS_GATE:
SAFE_TO_CONTINUE_OTHER_WORK: YES / NO
STATUS: OPEN
```

---

```
ERROR_ID: ERR-WS01-001
WORKSTREAM: WS01 (Video Understanding)
SEVERITY: MEDIUM
CLASS: CODE
FILE: src/infrastructure/audio/whisper_transcription_service.py:105
COMMAND: (auditoria WS01)
EXACT_ERROR: language="pt" hardcoded na chamada de transcrição Whisper
REPRODUCTION: ler whisper_transcription_service.py linha 105
OBSERVED_EVIDENCE: parâmetro de idioma fixo, sem auto-detecção nem configuração
EXPECTED_BEHAVIOR: idioma deve ser parametrizável ou auto-detectado pelo Whisper, nunca fixo
IMPACT: viola regra de "nenhum default hardcoded"; transcrição de vídeos em outros idiomas fica incorreta
BLOCKS_GATE: GATE_1
SAFE_TO_CONTINUE_OTHER_WORK: YES
STATUS: OPEN
```

```
ERROR_ID: ERR-WS10-001
WORKSTREAM: WS10 (Integration)
SEVERITY: MEDIUM
CLASS: CONTRACT
FILE: src/application/ports/youtube_gateway.py
COMMAND: mypy src/
EXACT_ERROR: attr-defined em publish_video.py linhas 87,106,128,155,179
REPRODUCTION: rodar mypy src/ após integração WS07/WS08
OBSERVED_EVIDENCE: YouTubeGatewayPort declara apenas 3 métodos abstratos (get_authenticated_channel,
  list_channel_videos, enrich_video_metadata); PublishVideoUseCase chama upload_video,
  get_video_status, update_video_metadata, set_thumbnail, update_video_privacy — todos já
  implementados em YouTubeClient mas não declarados no port
EXPECTED_BEHAVIOR: port deve declarar todos os métodos usados pelos casos de uso que dependem dele
IMPACT: mypy falha com 5 erros attr-defined; não bloqueia execução em runtime (duck typing funciona)
BLOCKS_GATE: nenhum gate crítico (cosmético para mypy), mas decisão arquitetural pendente
SAFE_TO_CONTINUE_OTHER_WORK: YES
STATUS: OPEN (requer decisão: expandir YouTubeGatewayPort ou criar port de publishing separado)
```

```
ERROR_ID: ERR-WS04-001
WORKSTREAM: WS04 (Market Research)
SEVERITY: LOW
CLASS: DEPENDENCY
FILE: src/infrastructure/trends/
EXACT_ERROR: diretório vazio, sem implementações
OBSERVED_EVIDENCE: interfaces SearchProvider/TrendingProvider/WebTrendProvider definidas em
  evidence_providers.py, mas nenhuma implementação concreta (YouTubeSearchProvider,
  YouTubeTrendingProvider, ChannelHistoryProvider) existe
EXPECTED_BEHAVIOR: providers reais implementados para enriquecimento de pesquisa de mercado
IMPACT: EvidenceAggregator funciona mas com fontes de mercado incompletas (graceful degradation
  já cobre isso retornando UNAVAILABLE)
BLOCKS_GATE: GATE_3 (parcialmente — infraestrutura correta, providers faltando)
SAFE_TO_CONTINUE_OTHER_WORK: YES
STATUS: OPEN
```

```
ERROR_ID: ERR-WS01-002
WORKSTREAM: WS01 (Video Understanding)
SEVERITY: BLOCKER
CLASS: CODE
FILE: src/infrastructure/ai/claude_vision_provider.py:230
EXACT_ERROR: frame_interval_seconds hardcoded to 5.0, comment falsely claims it matches FFMpegProcessor default; real interval is duration/(max_frames-1)
IMPACT: for any video not ~495s long, all reported timestamps to Claude Vision are wrong, corrupting key moments/scene timing downstream
BLOCKS_GATE: GATE_01
DETERMINISTIC_FIX: YES — read the real interval used by extract_frames() and pass it through instead of a literal 5.0
STATUS: FIXED (BUILDER-01-FIX2, pending re-audit)
```

```
ERROR_ID: ERR-WS01-003
WORKSTREAM: WS01 (Video Understanding)
SEVERITY: BLOCKER
CLASS: CODE
FILE: src/interfaces/cli/pipeline_commands.py:913,942,1002 ; src/interfaces/cli/main.py:347-372
EXACT_ERROR: hardcoded default "Arma Reforger" on --game CLI option (3 places) and _build_optimization_proposal() unconditionally returns hardcoded "Arma Reforger PS5" branded content
IMPACT: violates FIX02 game-agnostic requirement in live, reachable CLI commands
BLOCKS_GATE: GATE_01
DETERMINISTIC_FIX: YES — remove hardcoded default (use None/empty), remove/replace hardcoded proposal content with real analysis-driven data
STATUS: FIXED (corrective wave, pending re-audit)
```

```
ERROR_ID: ERR-WS01-004
WORKSTREAM: WS01 (Video Understanding)
SEVERITY: HIGH
CLASS: CODE
FILE: src/application/ports/ai_provider.py:38-56
EXACT_ERROR: ValueSignal enum incomplete (missing TACTICAL_DIALOGUE, STORY_PROGRESS, USELESS_TRAVEL, SILENCE_WITHOUT_CONTEXT, NO_PROGRESS) and never instantiated by any real provider — dead code, only exercised by tests written to match the incomplete set
IMPACT: FIX05 value signals not actually driving frame/moment selection anywhere
BLOCKS_GATE: GATE_01
DETERMINISTIC_FIX: YES — complete the enum, wire ClaudeVisionProvider to actually emit ValueSignal per analyzed segment
STATUS: FIXED (corrective wave, pending re-audit)
```

```
ERROR_ID: ERR-WS04-002
WORKSTREAM: WS04 (Market Research)
SEVERITY: BLOCKER
CLASS: CONTRACT
FILE: src/application/services/evidence_aggregator.py ; src/infrastructure/trends/*.py
EXACT_ERROR: EvidenceAggregator and all 3 providers (search/trending/channel_history) have zero production callers — orphaned code. collect(video_id) receives no ContentIdentity/Summary/Transcript/KeyMoments. YouTubeSearchProvider hardcodes query="gaming highlights gameplay" and YouTubeTrendingProvider hardcodes regionCode=BR/videoCategoryId=20 for every video.
IMPACT: FIX08 market research is not integrated into any executable pipeline; when it is, it would still be content-agnostic (same query for every video)
BLOCKS_GATE: GATE_04
DETERMINISTIC_FIX: YES — wire EvidenceAggregator into the packaging/thumbnail pipeline callers; derive query/region/category from ContentIdentity instead of constants
STATUS: FIXED (corrective wave, pending re-audit)
```

```
ERROR_ID: ERR-WS05-002
WORKSTREAM: WS05 (SEO/Packaging)
SEVERITY: BLOCKER
CLASS: CONTRACT
FILE: src/application/services/packaging_optimizer.py ; src/interfaces/cli/pipeline_commands.py:612
EXACT_ERROR: PackagingOptimizer has zero production callers (dead code). The real production SEO step (_generate_seo in pipeline_commands.py) ignores optimization_level and hardcodes `selected = title_candidates[0]` — the exact anti-pattern FIX09 was supposed to eliminate, still present in the live MAX path.
IMPACT: MAX SEO packaging does not exist in the reachable pipeline; title selection remains index-0, not scored
BLOCKS_GATE: GATE_05
DETERMINISTIC_FIX: YES — wire PackagingOptimizer into _generate_seo when optimization_level==MAX, replacing the [0] selection
STATUS: FIXED (corrective wave, pending re-audit)
```

```
ERROR_ID: ERR-WS06-002
WORKSTREAM: WS06 (Thumbnail MAX)
SEVERITY: BLOCKER
CLASS: CODE
FILE: src/application/services/thumbnail_pipeline.py ; src/application/use_cases/video/generate_thumbnails.py:216-217,180
EXACT_ERROR: concept.get("score", 85) always returns the default because concept dicts never carry a "score" key; text_overlay always None making title-pair scoring constant. Net effect: ThumbnailQualityGate always returns the same score (92.0) regardless of title/video — winner is always "A" empirically verified across 3 different titles.
IMPACT: FIX10 winner selection is not actually quality/title-driven; functionally equivalent to picking candidates[0]
BLOCKS_GATE: GATE_06
DETERMINISTIC_FIX: YES — attach real per-concept score from _score_concepts() to each concept dict; pass real text_overlay/title into the pairing scorer
STATUS: FIXED (round-3 AUDITOR-06-B3 PASS — overlay length equalized across concepts A/B/C by title-derived formula, concept_score widened to real theme-overlap signal, title-dependent tie-break added. Independent auditor ran own 10-title adversarial set: distribution A=3/B=3/C=4, no structural bias. GATE_06_READY: PASS.)
```

```
ERROR_ID: ERR-WS06-003
WORKSTREAM: WS06 (Thumbnail MAX)
SEVERITY: HIGH
CLASS: CONTRACT
FILE: src/application/services/thumbnail_pipeline.py (ThumbnailResearchService.build)
EXACT_ERROR: "web research" is 100% hardcoded static payload, zero HTTP calls anywhere in the thumbnail pipeline; presented as a ThumbnailResearch evidence artifact with no UNAVAILABLE/synthesized status marker, unlike this codebase's own established pattern (vidIQ VIDIQ_AUTH_REQUIRED etc.)
IMPACT: violates FIX08/FIX10 "no fabricated data" requirement — silently substitutes fabricated data as if it were research
BLOCKS_GATE: GATE_06
DETERMINISTIC_FIX: YES — either implement a real web/vidIQ-similar-thumbnails provider, or explicitly mark this artifact status=UNAVAILABLE/SYNTHESIZED_LOCAL instead of presenting static data as research
STATUS: FIXED (corrective wave, pending re-audit)
```

```
ERROR_ID: ERR-WS07-002
WORKSTREAM: WS07 (YouTube Publisher)
SEVERITY: BLOCKER
CLASS: CONTRACT
FILE: src/application/use_cases/publishing/publish_video.py ; src/interfaces/cli/pipeline_commands.py (_run_remote) ; src/interfaces/cli/main.py (_upload_video)
EXACT_ERROR: PublishVideoUseCase (containing correct FIX11/FIX12 logic) has zero production callers. Two other reachable paths bypass it: (1) main.py upload-video command can upload directly with privacy_status=public from a raw CLI flag with no private-first enforcement; (2) pipeline_commands.py::_run_remote (the documented golden path) has no processing-wait/poll logic at all before setting public.
IMPACT: FIX11/FIX12 protections do not exist on any path a user can actually invoke
BLOCKS_GATE: GATE_07
DETERMINISTIC_FIX: YES — make _run_remote call the real processing-wait poll before privacy transition; remove or gate the direct-public upload option in main.py upload-video
STATUS: FIXED (corrective wave, pending re-audit)
```

```
ERROR_ID: ERR-WS08-002
WORKSTREAM: WS08 (Remote Verifier + Rollback)
SEVERITY: BLOCKER
CLASS: CODE
FILE: src/application/use_cases/verifying/verify_remote_publication.py (execute(), lines ~76-126)
EXACT_ERROR: _set_final_privacy() (which actually flips privacy to public) runs BEFORE metadata/thumbnail mismatches are evaluated (has_mismatches computed only at line 105, after step 5). A mismatch only produces a "VERIFICATION_PARTIAL" status returned after the video is already public — never blocks or reverses set_public. Test test_state_machine_prevents_public_without_verify explicitly documents and accepts this behavior in its own comments.
IMPACT: FIX13 core requirement (ANY verify failure blocks public) is not implemented — directly contradicts spec
BLOCKS_GATE: GATE_08
DETERMINISTIC_FIX: YES — reorder execute() to compute all mismatches BEFORE calling _set_final_privacy(); raise/block if any mismatch found; rename or rewrite the misleading test to actually assert set_public was not called
STATUS: FIXED (corrective wave, pending re-audit)
```

```
ERROR_ID: ERR-WS08-003
WORKSTREAM: WS08 (Remote Verifier + Rollback)
SEVERITY: HIGH
CLASS: CODE
FILE: src/application/use_cases/verifying/verify_remote_publication.py (_verify_privacy, lines 256-268)
EXACT_ERROR: if the post-set_public GET readback shows privacy_verified=False (no exception, just wrong state), no rollback is attempted — silently swallowed as "rollback_status": "NOT_REQUIRED"
IMPACT: FIX14 "if readback fails, rollback" requirement not implemented for the no-exception case
BLOCKS_GATE: GATE_08
DETERMINISTIC_FIX: YES — when privacy_verified is False after set_public, explicitly call _attempt_rollback()
STATUS: FIXED (corrective wave, pending re-audit)
```

```
ERROR_ID: ERR-WS09-002
WORKSTREAM: WS09 (Production Cleanup)
SEVERITY: BLOCKER
CLASS: CODE
FILE: src/application/orchestrators/master_orchestrator.py::publish() (lines 231-270) ; src/interfaces/cli/main.py publish command (~846-885)
EXACT_ERROR: master_orchestrator.publish() constructs PublicationResult(status="PUBLISHED") with zero YouTube API calls (no YouTubeClient/youtube_gateway/upload_video imports at all). CLI `publish` command calls this then unconditionally prints "Status: VERIFIED" with no real verification. Reachable via `make publish VIDEO_ID=<id>`. Untested (no test file references master_orchestrator).
IMPACT: exactly the FALSE_PUBLICATION_SUCCESS_REACHABLE=TRUE condition the protocol forbids
BLOCKS_GATE: GATE_09
DETERMINISTIC_FIX: YES — delete/disable this publish command and master_orchestrator.publish() false path, or wire it to call the real publish-local/_run_remote flow
STATUS: FIXED (corrective wave, pending re-audit)
```

```
ERROR_ID: ERR-LINT-001
WORKSTREAM: WS10 (Integration)
SEVERITY: LOW
CLASS: CODE
FILE: vários (verify_remote_publication.py, analyze_video.py, youtube_max_optimizer.py,
  claude_vision_provider.py, real_seo_provider.py)
EXACT_ERROR: 12 erros mypy + 7 violações ruff (imports não usados, imports desordenados,
  variáveis não usadas, union-attr em claude_vision_provider.py, RateLimitError.retry_after)
EXPECTED_BEHAVIOR: código limpo sem warnings de lint/type-check
IMPACT: não bloqueia runtime; débito técnico cosmético
BLOCKS_GATE: nenhum
SAFE_TO_CONTINUE_OTHER_WORK: YES
STATUS: OPEN (maioria fixável com `ruff check . --fix`)
```
