---
name: capas-que-funcionam
description: Análise objetiva das capas que mais crescem no nicho (spec 017) — brilho, contraste, saturação, cores quentes, peso de letreiro, lado do personagem — comparando outliers e demais; vira dicas para o prompt do Gemini. Use ao criar ou revisar thumbnails, ao preparar capas ou quando perguntarem que tipo de capa traz público.
---

# Capas que funcionam

Código: `src/application/services/thumb_market.py`. Baixa só miniaturas públicas de hosts oficiais (`fetch_official_thumbnail`) e mede com Pillow/NumPy (proxies explicáveis, sem copiar arte).

- Grava `storage/market/thumbs-AAAA-MM-DD.json` (perfis médios de outliers × demais).
- `thumb_hints()` devolve 2 a 4 frases quando a diferença é grande; elas entram no `prompt.md` da caixa do Gemini (`storage/cover_inbox/<vídeo>/`).
- **Fluxo da capa:** o Gemini (app grátis, conta do dono) cria; o GPT (Codex) refina só o resto; o **GPNVG-18 é travado** — é o que o Gemini desenhou (memória `feedback-gpnvg18-so-gemini`, `protect.json` da caixa). Nenhuma dica fala do óculos.
- A capa só chega ao canal por `aplicar capas` (ordem do dono ou ordem permanente), com leitura de volta, e vira experimento.
