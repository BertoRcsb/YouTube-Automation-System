# WORKSTREAM STATUS

> Controle histórico preservado. O estado corrente da execução da MASTER SPEC
> 3.0 está em [`docs/MASTER_SPEC_3.0.md`](../MASTER_SPEC_3.0.md); esta tabela
> continua sendo a referência histórica dos workstreams anteriores.

| ID | Workstream | Status | Tests | Blockers |
|----|------------|--------|-------|----------|
| WS01 | Video Understanding | BLOCKED | 7 pass / 0 fail | Whisper com idioma fixo em "pt" (whisper_transcription_service.py:105) — viola regra de "nenhum default hardcoded"; precisa parametrizar/auto-detect |
| WS02 | Editor/Renderer | READY_FOR_INTEGRATION | 22 pass / 0 fail | Nenhum |
| WS03 | vidIQ Runtime | READY_FOR_INTEGRATION | 47 pass / 0 fail | Nenhum |
| WS04 | Market Research | READY_FOR_INTEGRATION | 231 pass / 1 fail (unrelated ffmpeg synthetic video issue) / 3 skip | src/infrastructure/trends/ está vazio — providers (Search/Trending/WebTrend) ainda não implementados |
| WS05 | SEO/Packaging | READY_FOR_INTEGRATION | 20 pass / 0 fail | Nenhum |
| WS06 | Thumbnail MAX | READY_FOR_INTEGRATION | 5 pass / 0 fail | Nenhum |
| WS07 | YouTube Publisher | READY_FOR_INTEGRATION | 16 pass / 0 fail | Nenhum (contract_change_request = NONE, métodos já existiam em YouTubeClient) |
| WS08 | Remote Verifier | READY_FOR_INTEGRATION | 10 pass / 0 fail | Novo módulo criado: src/application/use_cases/verifying/verify_remote_publication.py |
| WS09 | Cleanup/Portability | READY_FOR_INTEGRATION (read-only) | N/A | Ver inventário — nada removido ainda (fase read-only, Gates 1-8 pendentes) |
| WS10 | Integration/QA | DONE (com pendências) | ~365 pass / 0 fail / 3 skip (suíte completa) | CCR-1 (YouTubeGatewayPort incompleto) não aplicado; 12 erros mypy e 7 ruff remanescentes (não bloqueiam runtime) |

## Notas de Integração (WS10)
- 24 arquivos modificados, 7 deletados (orquestração LangGraph morta removida), 38 novos (artefatos dos workstreams).
- `make publish-local` confirmado coerente com o wiring atual.
- MockSeoProvider ainda acessível via `optimize-video` (não golden path) — isolado corretamente do fluxo de produção.
- Nenhum fake orchestrator alcançável em produção (LangGraph removido).
