---
name: texto-natural
description: "[project] Use ao escrever ou revisar o título de um Short, a legenda de um Reel ou o letreiro de uma capa vertical 9:16. Ensina a soar como quem viveu a cena (natural, humano, coerente com o trecho) e a gerar 5 variações. Use também quando o texto sair com cara de rótulo de evento."
---

# Texto natural (Short, Reel, capa vertical)

Origem do problema: `daily_game_events.py` (linhas 22-31) tem rótulos fixos ("Explosão observada no jogo", "Avanço tático observado no jogo"). Texto montado a partir deles soa como etiqueta, não como gente.

## 1. Regra de ouro
- Voz de quem viveu a cena, não de quem catalogou.
- Um detalhe concreto + uma emoção ou uma pergunta.
- Só afirmar o que o trecho mostra. Sem número, lugar, nome ou desfecho inventado; na dúvida, assista ao trecho.
- Capa: até 6 palavras, sem emoji. Título de Short: até 100 caracteres, no máximo 1 emoji.
- Nunca repetir a mesma estrutura nas últimas 8 publicações (confira `storage/channel_inventory/videos.json`).

## 2. O que evitar (e por quê)
- Rótulo de evento ("explosão no saco de areia", "tiro no muro", "combate observado no jogo"): vem do rótulo fixo do sistema, descreve o tipo e não a cena.
- Substantivo + preposição + objeto, sem verbo ("Apoio tático no Arma Reforger!"): ninguém fala assim, não há ação nem pessoa.
- Fila de emojis (🚗💥): ocupa o lugar do detalhe que faltou.
- Caixa alta total: em Shorts BR de fora, 85% dos outliers e 91% dos demais já usam (ps5_br); não diferencia, só grita.
- Hashtags dentro do texto da capa: poluem a imagem; hashtag fica na legenda.
- Molde fixo ("Arma Reforger PS5: ... 💥"): o jogo no começo não separa os que crescem (arma_int: 30% outliers × 32% demais).

## 3. Receita de variações
De um mesmo trecho, escreva 5, cada uma com ângulo diferente:
1. Pergunta ("Você atiraria?")
2. Testemunha em 1ª pessoa ("Estourou do meu lado")
3. Suspense com reticências ("Atravessou a rua… e tinha mais.")
4. Contraste ou número concreto ("a 100 metros", "quatro no mesmo lugar")
5. Confissão ou humor ("Achei que era fácil.")

Como escolher: (a) a que um jogador diria de verdade em voz alta; (b) a mais específica; (c) a que não repete a estrutura das 8 últimas. Descarte as que afirmam algo que o trecho não mostra.

## 4. Pares ruim → bom
Ruim vem dos nossos Shorts ou do molde fixo; bom é exemplo de forma, troque o detalhe pelo que o trecho realmente mostra.
- Explosão: "Explosão no saco de areia" → "Estourou do meu lado. Corri ou fiquei?"
- Tiro à distância: "Tiro no muro" → "Inimigo atravessando a rua a 100 metros… e tinha mais." (nosso, 479 views)
- Resgate: "Apoio tático no Arma Reforger! 🚗💥" (46 views) → "Ele ainda respira. Corri pra salvar."
- Avanço em cidade: "Avanço tático observado no jogo" → "Eles estavam entocados nas casas. Granada resolve?" (nosso, 336 views)
- Morte: "Morte de jogador observada no jogo" → "Quem é esse de laranja no meio da rua? Você atiraria?" (nosso, 290 views)
- Humor: "O inimigo está tomando a base!" (2 views) → "“é, vamos ver se vai dar 4A”" (nosso, 143 views; fala real do trecho)
Padrão de fora (só forma, nada copiado): frase curta de reação ("They thought this was normal transport", 63 mi, 18,6× a mediana do canal) e fórmula de duas ou três palavras com um dado ("WIND BALLISTICS", 34×).

## 5. Adaptação
Instagram (legenda Reel):
- 1ª linha prende (pergunta, fala ou suspense). 1 a 2 frases no total.
- Até 5 hashtags, só no fim. Sem o molde "Arma Reforger PS5: ... 💥".
- Exemplo: "Atravessou a rua a 100 metros e vinha mais gente atrás. Você segurava a posição?" + #armareforger #ps5 #milsim

Capa vertical 9:16:
- 1 a 3 palavras fortes ou uma frase curta (até 6), sem emoji, nunca o nome do evento.
- Exemplos: "E TINHA MAIS", "VOCÊ ATIRARIA?", "Corri pra salvar". Respeite as áreas seguras da interface e o GPNVG-18 travado (ver `capas-que-funcionam`).

## Lições do Hermes
- Nossos melhores Shorts de Arma (479, 336, 290 views) soam como quem estava lá; os piores (2 a 15 views) soam como rótulo ou aviso ("O inimigo está tomando a base!", "Apoio tático...").
- Nos Shorts de fora, o que cresce é reação ou dado curto, não o nome do jogo na frente: arma_int tem jogo no começo em 30% dos outliers e 32% dos demais.
- O tom mecânico nasce dos rótulos fixos do código; a correção é no texto (variações + conferir contra o trecho), não em mais emojis.
- Título de Short com sufixo de live ("| ... AO VIVO") e mais de 14 palavras teve a pior leitura (6 views); corte o sufixo.
- Toda reescrita traz "confirme com o trecho"; o texto não pode afirmar o que a cena não mostra.
- Títulos genéricos ("Qual é a melhor rota?") ficam perto de 60 views; os que descrevem cena concreta passam de 300.
