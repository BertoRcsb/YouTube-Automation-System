# WS04 — Market Research

## Missão
Produzir MarketResearchBundle a partir de VideoUnderstandingResult usando fontes core (YouTube Search, Trending, Channel History, Analytics quando disponível) e opcionais (vidIQ, Web trends).

## Regras
- Queries baseadas em content identity/game/topic/summary/transcript/key moments — nunca principalmente em filename.
- YouTube Search deve enriquecer top results com statistics/snippet/duration/channel/published date quando possível.
- MarketResearchBundle separa por fonte: source, status, data, confidence, query, timestamp.
- Nenhum dado inventado. UNAVAILABLE é válido; nunca substituir por zero fictício.

## Ownership
- `src/application/services/evidence_aggregator.py`
- `src/infrastructure/trends/`
- Providers relacionados à pesquisa.

Não gerar SEO (propriedade do WS05).
