# WS03 — vidIQ Runtime

## Missão
vidIQ deve ficar persistentemente autenticável: OAuth inicial → credential/refresh seguro via SecretProvider → execuções seguintes fazem load+refresh automático sem repedir auth se ainda válido.

## Fluxo antes de qualquer tool
connect → discover → balance → runtime cost → CreditBudgetGuard → execute.

## Regras
- Não hardcode custo.
- Não usar `allow_credits=True` hardcoded; crédito pago só com `VIDIQ_CREDITS=1` explícito.
- Nesta máquina: não consumir crédito real — testar via fake MCP.
- Se OAuth revogado: `VIDIQ_AUTH_REQUIRED`.

## Output: VidIQRuntimeStatus
auth, connected, tools, balance, credit_policy + providers funcionais para keywords, trends, outliers, similar videos, similar thumbnails, video understanding quando disponível.

## Ownership
`src/infrastructure/vidiq/` e seus testes. Não alterar pipeline principal.
