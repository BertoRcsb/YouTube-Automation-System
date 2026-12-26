# Contratos de publicação: evidência local e limite remoto

## Referência e decisão de substituição

A base `7de9aab7a84cf13247ecce68dc1d93bdea382600` preserva a publicação
original do proprietário e exige aprovações separadas, `OwnerOrder`,
identidade do canal e provas de leitura de volta.

Os módulos históricos `tests/e2e/test_publish_local_failures.py` (8 casos)
e `tests/e2e/test_publish_local_golden_path.py` (1 caso) estão preservados
no Git nessa revisão. Eles montavam `FakeYouTubeClient`, OAuth artificial,
`FakeVidiqProvider`, vídeo sintético 720p, URLs sem evidência e, em alguns
casos, reduziam o score a zero. Não exercitavam o contrato atual da
publicação autorizada. Em CI #19 (base baa4c399, job 159197432588) e CI #23
(job 160377799290), os mesmos sete casos falharam; na candidata, repetição
isolada de rede com os nove casos deu **7 failed / 2 passed**. Os dois
aparentes PASS eram vacuosos: a preparação falhava antes da discrepância
remota alegada. O golden local tinha score 91,17/100, mas falhava
corretamente no gate de thumbnail. O vazamento de diagnósticos já foi
corrigido; não reduzir limiares nem forçar um PASS com vídeos/credenciais
falsos.

Na spec 035, por autorização explícita, os dois módulos simulados obsoletos
foram **substituídos**, não escondidos por skip, xfail ou continue-on-error.
Todos os nove contratos estão mapeados abaixo para testes reais locais
obrigatórios e para critérios de aceitação externa NOT_RUN. O job separado
que apenas repetia as simulações inválidas foi retirado, porque o
`test-real-local` obrigatório executa os arquivos substitutos sem conftest.
`scripts/check_test_classification.py` verifica a coleta de cada nó de
substituição, a presença dos arquivos no job obrigatório, `--noconftest`,
e a ausência dos dois módulos/job obsoletos na execução. API, unit Linux,
daily-flow, PostgreSQL e Windows full unit permanecem com gates próprios.

O helper compartilhado antigo, ainda usado em duas regressões unitárias
herdadas, foi movido sem mudança de lógica para
`tests/fakes/legacy_youtube.py`. Não é importado por E2E real e não é prova
de serviço externo. Não foram criados doubles novos.

## Gate local obrigatório sem doubles

- `tests/unit/test_legacy_publication_local_contracts.py`: políticas reais
  de resultado/readback, processamento, staging, retomada, escopo,
  integridade dos artefatos, privacy/schedule, ordem de despacho e
  finalização, ledger/vidIQ. As entradas de valor são explicitamente locais;
  o teste AST comprova apenas estrutura de código, não uma transação remota.
- `tests/integration/test_release_readiness_real.py`: fonte 1920x1080,
  render/FFprobe e cinco hashes vinculados; OrderLedger real exclui
  alvo/canal/operação/pacote incorretos, expiração e replay. CLI MAX real
  chega a READY_FOR_REVIEW, aprova localmente e recusa cada erro de
  manifesto/hash/ordem por razão exata, sem upload.
- `tests/e2e/test_local_publication_guards_real.py`: miniatura válida acima
  do limite foi recusada pela qualidade, aprovação recusada, fonte e bytes
  preservados, nenhum recibo remoto; READY malformado sem ordem não publica;
  crédito vidIQ recusado em ledger real, sem gasto ou credencial.
- `tests/integration/test_public_seo_metadata.py` e
  `tests/integration/test_real_local_gate.py`: SEO sem diagnóstico interno,
  ingestão, FFmpeg, resolução, integridade e recusas diárias.

O comando do gate está em `.github/workflows/ci.yml` e inclui também os
demais contratos reais da candidata. Para a auditoria focal:
```shell
python -m pytest --noconftest -o addopts='' -v \
  tests/unit/test_legacy_publication_local_contracts.py \
  tests/integration/test_release_readiness_real.py \
  tests/e2e/test_local_publication_guards_real.py
python scripts/check_test_classification.py
```
A lista de testes define aceite, não afirma PASS até a execução verificada.

## Mapa exato dos nove casos substituídos

As abreviações de classes abaixo referem-se a
`tests/unit/test_legacy_publication_local_contracts.py`: **Policy** =
`TestLocalPublicationPolicy`; **Readback** =
`TestLocalCurrentReleaseReadback`; **Credit** = `TestLocalVidIQCreditPolicy`.
**Guard** = `tests/e2e/test_local_publication_guards_real.py`;
**Readiness** = `tests/integration/test_release_readiness_real.py`.
O classificador contém os node IDs completos e protege sua execução obrigatória.

| Teste histórico | Prova local atual, motivo de recusa | Aceitação externa NOT_RUN |
|---|---|---|
| `test_processing_failed_blocks_public` | Policy::`test_upload_refuses_failed_timeout_and_missing_readback`: status failed/ausente recusa “Upload processing failed or unconfirmed”; `test_legacy_entrypoint_persists_attempt_and_gates_every_stage_before_finalization` verifica persistência de identidade/recibo antes do gate, sem prosseguir para escrita seguinte. | Um objeto de teste autorizado cujo processamento real falhou; recibo e leitura real, não promoção. |
| `test_processing_timeout_blocks_public` | Mesmo teste de status pending recusa “Upload processing pending or poll timed out”; Policy::`test_actual_receipt_value_object_does_not_lose_identity_when_rejected` preserva identidade/hash do recibo local recusado; ordem estrutural verificada. | Um processamento real não concluído no prazo, leitura real e comprovação de que permanece privado. |
| `test_metadata_mismatch_blocks_public` | Policy::`test_metadata_and_rollback_snapshot_comparison_rejects_changed_fields` compara campos reais locais; Readback::`test_stale_receipts_cannot_substitute_current_verification` recusa “current metadata differs”; gate de cada etapa precede a próxima escrita e a finalização. | Discrepância real entre metadados aprovados e leitura após escrita autorizada. |
| `test_thumbnail_verify_fail_blocks_public` | Policy::`test_thumbnail_url_comparison_is_not_image_attestation` recusa “Thumbnail readback failed”, URL igual não substitui conteúdo; Readback recusa “thumbnail content readback failed”; Guard::`test_native_render_quality_refusal_blocks_approval_and_upload` usa mídia real para recusa local; AST comprova readback de conteúdo antes de visibilidade. | Leitura CDN/conteúdo real divergiu da miniatura aprovada após escrita autorizada; nunca promover sem confirmação. |
| `test_public_readback_fail_rolls_back` | Policy::`test_unverified_privacy_rollback_is_failure_not_success` recusa recibo local “Privacy readback failed” e confirma estruturalmente releitura/recusa do rollback; Readback recusa “current privacy differs”; ordem estrutural não finaliza antes de todos gates. | Tentativa de promoção autorizada e leitura falha, rollback real para snapshot privado e comprovação de restauração. |
| `test_rollback_fail_marks_failed` | Mesmo teste Policy confirma ramo real que levanta “snapshot rollback could not be verified” e handler que marca PUBLISH FAILED sem finalizar ordem, mais recusa de recibo de falha. AST/política não demonstram efeito remoto. | Uma falha real de restauração após mudança autorizada em canal descartável, estado final e alerta/reconciliação comprovados. |
| `test_vidiq_unavailable_degrades` | Policy::`test_unavailable_vidiq_preserves_degradation_reason_without_evidence_fabrication`: agregador real sem provedor retorna UNAVAILABLE, payload vazio, RECOVERY e razão VIDIQ_UNAVAILABLE_OR_INSUFFICIENT. Guard também prova ausência de chave e recusa local. | Indisponibilidade real do provedor, resposta comprovada; nenhuma publicação implícita nem gasto. |
| `test_vidiq_insufficient_credits_degrades` | Credit::`test_insufficient_credits_refused_without_network_or_debit` recusa VIDIQ_MIN_CREDIT_RESERVE e blocker VIDIQ_CREDITS_INSUFFICIENT; ledger real sem débito e custo desconhecido; Guard verifica falta de autorização/chave/saldo declarado zero. | Saldo real consultado autorizado, nenhuma chamada paga não autorizada, comportamento do fluxo real externo. |
| `test_publish_local_golden_path` | Readiness::`ReleaseArtifactsAndLedgerTests::test_native_media_release_binds_each_real_artifact_and_local_order` e `RealCliReleaseReadinessTests::test_max_preparation_review_and_fail_closed_order_boundary`: preparação MAX real, arquivo 1080p, áudio, miniatura real, manifesto/hash, aprovação local e rejeições exatas de ordem/artefato. Sem recibo de publicação. | Golden remoto integral: upload privado, metadata, thumbnail, processamento, promoção e monitoramento. |

## Aceitação externa separada (manual; nenhuma execução automática)

Todos os nove contratos externos permanecem **NOT_RUN**; as provas locais
não são substitutos equivalentes das operações remotas. Não converter
NOT_RUN em PASS nem testar falha/rollback na conta de produção. Nenhum job CI
automático deve ter credenciais, acionar upload/promoção ou gastar créditos.

Para efetuar uma aceitação externa individual, obter autorização específica
para a exata operação (inclusive upload privado; qualquer alteração de
visibilidade é separada), canal de laboratório explicitamente identificado,
mídia própria descartável, identificação de ordem e hashes aprovados,
orçamento discutido para vidIQ e uma condição real verificável. Registrar
leituras antes/depois, status de processamento, receipts, resultado da
reconciliação e evidência de restauração. Um resultado não observável,
falta de ambiente/credencial/autorização ou condição não reproduzível
continua NOT_RUN; não fabricar respostas nem forçar falha em serviço real.

## Evidência focal da candidata local

A execução isolada de rede do lote substituto retornou 25 testes aprovados e
36 subtests (73,87 s), incluindo golden MAX local e o novo caso de rollback
por política/AST. As duas regressões unitárias que usam o helper legado
movido retornaram 13 aprovados. Classificação: 4041 casos (3954 unit, 80
integration, 4 API, 3 E2E), nove cenários antigos vinculados a 13 nós locais
obrigatórios. Ruff e formatação aprovados; diff sem erros de espaço.
CI remoto completo e aceitação externa ainda pendentes; nenhum resultado
local é evidência de operação externa.
