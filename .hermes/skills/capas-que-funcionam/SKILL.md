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

## O que o estudo de 2026-12-11 mostrou (spec 018, `specs/018-estudo-o-que-funciona/estudo.md`)
Base: 3.812 vídeos de 80 canais; outlier = views ≥ 2× a mediana do próprio canal.
- **Arma (outliers):**
  - cena **de dia** e clara;
  - **um** assunto com papel (sniper, piloto, soldado);
  - **1 a 3 palavras grandes** no topo ("LONE SNIPER", "AMAZÔNIA", "VIDA REAL?");
  - detalhe de história (distância "500m", bandeira do Brasil);
  - pouca marca.
- **Nossas capas:** escuras e repetitivas. Brilho 62 contra 85–87 do nicho; contraste 62 contra 75. O mesmo soldado e o mesmo letreiro aparecem várias vezes, sempre com selo, barra e logos.
- **GT7:** um carro em destaque, visto de trás em 3/4 ou de lado, de dia, quase sem texto, logo PS5 pequeno; variação "X vs Y".
  - O universo `gran_turismo_7` do `thumbnail_universe.yaml` segue isso.
  - Soldado e GPNVG-18 só no Arma.
- Esses achados são padrões **candidatos**: só viram base depois de vencer experimentos no nosso canal. O CTR entra quando a Reporting API for ativada (`medir alcance`).

## Lições do Hermes
- No Arma, brilho e contraste médios de outliers e típicos são quase iguais (85,6 × 87,1); o que separa é um sujeito claro e 1 a 3 palavras grandes, não a cor.
- No GT7, outliers têm menos texto no topo (0,06 × 0,13) e menos saturação (77,9 × 91,1): carro de trás, de dia, sem letreiro.
- Capas repetidas (mesmo soldado e mesmo letreiro em 8 de 16 das nossas) não se diferenciam entre si; varie cena, luz e palavra, sem mexer no GPNVG-18.
- Nas nossas 16 capas, 10 repetem o soldado de pôr do sol (FRONTEIRA/TEXAS) e todas têm logos e quase todas selo; as de neve com "QUANTO TEMPO VOCÊ AGUENTA?" também são parecidas entre si. Brilho 65 × 84 e contraste 63 × 74 dos outliers de Arma.
- Nos outliers de Arma, o letreiro é de 1 a 3 palavras em letra limpa branca ou amarela (LONE SNIPER, AMAZÔNIA, REALISMO EXTREMO) e não há selo nem barra de marca; nas nossas, há 2 a 4 palavras com subtítulo, selo e barra.
- Número de série grande (#1, #2), círculo e seta vermelhos aparecem nos outliers de PS5 BR, mas só por causa de GTA 6; não copie para Arma ou GT7.
- No GT7, 10 de 16 capas de outliers são carro visto de trás ou em 3/4, de dia, em cena real e sem letreiro; 3 têm seta laranja apontando o carro e só as de evento oficial levam texto.
- Nos outliers de Arma, 12 de 16 capas têm 1 a 3 palavras e o texto no topo pesa mais que nos típicos (0,091 × 0,056); nenhuma tem selo de CORTE ou AO VIVO.
- Nossas capas novas já têm 1 palavra, céu claro e sem selo, mas ficaram em 1,0× a 2,1×, abaixo das de pôr do sol com AO VIVO (até 5,0×); com 106 views no topo isso é sinal fraco, então teste uma troca por vez.
