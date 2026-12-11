---
name: conferencia-de-capa
description: Use antes de mostrar ou aplicar qualquer capa (live, longo ou Short). Checklist objetivo de aprovar ou rejeitar - GPNVG-18 abaixado e nivelado, fuzil reto, 1 a 3 palavras, dia claro, sem selo, jogo certo. Rejeitada nunca vai ao dono.
---

# Conferência de capa

Regra: olhe a imagem de verdade (vision) e marque cada item. Um ✗ = rejeitar e pedir outra
(`receber capas` / novo `prompt.md`). Nunca "consertar" o óculos por outro modelo.
Fontes: `config/knowledge/thumbnail_universe.yaml` (blocos `nvg`, `estilos.estudo_018`, `universos`),
`specs/018-estudo-o-que-funciona/estudo.md`, `origins.md`.

## 1. Jogo certo (primeiro filtro)
- Arma Reforger: soldado e GPNVG-18 permitidos.
- Gran Turismo 7 (`universos.gran_turismo_7`): UM carro, de trás em 3/4 ou de lado, de dia, quase sem
  texto, "PS5 | GRAN TURISMO 7" pequeno. `proibido`: soldado, arma, fuzil, GPNVG-18, óculos de visão noturna.
  Qualquer soldado numa capa de GT7 = rejeitar.
- Short: nunca recebe capa 16:9. A API não aceita capa de Short (tarefa do Studio, `origins.md`).
  Capa 16:9 só para live e vídeo longo.

## 2. GPNVG-18 (travado, `nvg.travado: true`)
- Abaixado (`nvg.posicao: abaixado`), em uso diante dos olhos.
- 4 tubos numa fileira reta e nivelada (paralela à linha dos olhos e ao horizonte), ligados por UMA barra.
- Rejeite: tubos soltos em pé (parecem velas ou candelabro), óculos torto, caído, apontado para baixo,
  só 1 binóculo, menos ou mais de 4 tubos.
- Se falhou: não redesenhe nem proponha mudar o desenho. Peça nova geração no Gemini
  (o canônico é `storage/reference_assets/nvg_gpnvg18/canonico-gemini-recorte.png`).

## 3. Arma e cena
- Fuzil reto: coronha, corpo e cano numa linha contínua, sem dobra, degrau ou peça torta.
- Dia claro, céu visível, cores naturais. Noite, pôr do sol escuro e luz baixa = rejeitar (`estilos.estudo_018.proibido`).
- Um soldado em destaque (cerca de um terço da imagem), no máximo 2 figuras desfocadas ao fundo, sem multidão.
- Detalhe de história opcional ("600M", bandeira do Brasil no ombro).

## 4. Texto e marca
- Letreiro de 1 a 3 palavras, grande, no topo ("LONE SNIPER", "AMAZÔNIA", "VIDA REAL?").
  Letreiro de 2 a 3 linhas = rejeitar.
- Sem selo (CORTE / AO VIVO / GAMEPLAY), sem barra de marca no topo, sem nome do canal, sem rodapé de assinatura.
- Só uma marca pequena num canto: "PS5 | ARMA REFORGER".
- Sem gradiente ou faixa de cor atrás das letras, sem logos grandes empilhados.
- O texto bate com o título (sniper no título, sniper na capa).

## 5. Parecida demais com as outras?
O estudo achou ~8 de 16 capas nossas com o mesmo soldado e "FRONTEIRA EUA-MÉXICO". Compare com as últimas
em `storage/learning/live_thumbnails.json` (`entries[].linha1`, `cena`, `clima`). Mesma cena e mesma palavra = varie cena, luz e palavra.

## Como relatar
Uma linha por item (✓/✗) e o veredito: APROVADA ou REJEITADA + o que gerar de novo.
Capa escura (brilho nossas 62 contra 85–87 do nicho, contraste 62 contra 75) é motivo de ressalva.
Aplicar só com `aplicar capas` na mensagem atual do dono.

## Lições do Hermes
- A cor não separa outlier no Arma (brilho 85,6 × 87,1); o que separa é sujeito claro e 1 a 3 palavras.
- O estilo `estudo_018` usa `nvg.prompt_abaixado`; o rebatido saiu como tubos em pé.
