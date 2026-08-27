# WS06 — Thumbnail MAX

## Missão
Produzir ThumbnailResult a partir de VideoUnderstandingResult + MarketResearchBundle + PackagingDecision.

## Regras
- Thumbnail não é limitada a frame puro: pode usar frame real, frame tratado, composição, imagem gerada, asset oficial/licenciado, referência visual de pesquisa, ImageGenerationProvider/Canva/vidIQ thumbnail intelligence quando configurados.
- Pesquisar primeiro: top comparable videos, outliers, patterns, composição, contraste, texto, identidade visual do nicho.
- Gerar 3 conceitos reais: A=ACTION/IMPACT, B=TENSION/CURIOSITY, C=PAYOFF/OBJECTIVE → `candidate_A.jpg`, `candidate_B.jpg`, `candidate_C.jpg`, `selected_thumbnail.jpg`.
- Pode dramatizar visualmente; não pode vender evento completamente diferente do vídeo.
- CORE sempre disponível (frame extraction + local renderer); OPTIONAL (image generation, Canva, vidIQ) — falha opcional não destrói core.

## Ownership
- `src/application/services/thumbnail_generator.py`
- `src/application/services/thumbnail_pipeline.py`
- `src/application/use_cases/thumbnails/`
- `src/infrastructure/ai/thumbnail_provider.py`
