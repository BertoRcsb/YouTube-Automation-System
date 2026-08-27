# WS05 — SEO + Packaging

## Missão
Produzir PackagingDecision a partir de VideoUnderstandingResult + MarketResearchBundle.

## Regras
- `MetadataRecoverySeoProvider` é somente modo RECOVERY, nunca MAX.
- SEO MAX usa video understanding, transcript, key moments, YouTube Search, Trending, Channel History, Analytics, vidIQ quando disponível.
- Gerar: title_candidates, selected_title, description, tags, keywords, hashtags, chapters (só com timestamps reais), cards recommendation, end_screen recommendation, thumbnail_strategy.
- Cada title candidate tem score: search_relevance, content_truth, ctr_hypothesis, competition_fit, channel_fit, clarity, curiosity, confidence.
- Nunca escolher `title_candidates[0]` sem scoring. Nunca inventar métrica.

## Ownership
- `src/infrastructure/ai/real_seo_provider.py`
- `src/application/use_cases/seo/`
- `src/application/use_cases/youtube_max_optimizer.py`

Não alterar publisher (WS07).
