# Estudo: o que funciona em títulos, SEO e capas (2026-12-11)

## Fontes e amostra
- **3.812 vídeos públicos** de **80 canais**: os últimos 50 de cada um, coletados em 2026-12-11 pela YouTube Data API (só leitura).
  - **Grupos:**

    | Grupo | Canais |
    |---|---|
    | Arma BR | 10 |
    | Arma internacional | 14 |
    | GT7 BR | 3 |
    | GT7 internacional | 13 |
    | PS5 BR (games grandes) | 15 |
    | PS5 internacional | 11 |
    | concorrentes que o dono acompanha no vidIQ (`vidiq_list_competitors`) | 12 |
    | o próprio canal | 1 |

  - **Origem dos canais:**
    - busca pública dos vídeos mais vistos dos últimos 12 meses por jogo, em PT e EN;
    - as pesquisas das lives;
    - a lista de concorrentes do vidIQ.
    - Ficaram de fora canais oficiais e marcas (PlayStation, EA, Rockstar, MARCA).
  - **Arquivos:** `storage/market/channels.json`, `study-2026-12-11.json`, `analysis-titles-2026-12-11.json` e `analysis-thumbs-2026-12-11.json`.
- **Métrica:** `ratio = views do vídeo ÷ mediana do próprio canal`, no mesmo formato (longo, Short ou live), só com vídeos de 3 dias ou mais e amostra de pelo menos 5 por canal.
  - Outlier = `ratio ≥ 2` (mesmo critério do vidIQ).
  - Resultado: **720 outliers**.
  - Isso substitui as views/hora, que favoreciam vídeos novos.
- **Capas:**
  - perfil objetivo (brilho, contraste, saturação, cores quentes, peso de texto) de 40 outliers × 40 vídeos típicos por grupo;
  - leitura visual das folhas de contato com os 16 maiores de cada grupo.
- **Limites (o que ainda não entra):**
  - **CTR e impressões:** a YouTube Reporting API (relatório `channel_reach_basic_a1`) está **desativada** no projeto do Google. Falta 1 clique do dono (link no handoff). Depois disso, o CTR entra pela ordem `medir alcance`.
  - **vidIQ:** saldo **0** até 13/12 20:28 (Brasília). Só o tool grátis de concorrentes rodou. Outliers do vidIQ, "trocas de título/capa que deram certo" (`vidiq_title_thumbnail_wins`) e nota de capa ficam para depois da renovação, dentro do teto de 300 créditos.
  - **Amostras pequenas:** GT7 BR tem 3 canais, e as lives com outliers são poucas. Essas conclusões estão marcadas como "baixa".

Confiança: **alta** (padrão claro em vários canais e grupos), **média** (padrão claro, mas amostra ou grupos limitados), **baixa** (sinal fraco ou amostra pequena).

## 1. Formato: onde está o crescimento

| Achado | Dado | Confiança |
|---|---|---|
| **Live quase nunca vira outlier**, nem em canal grande | Outliers em lives: Arma BR 6 de 77; Arma internacional 4 de 81; GT7 internacional 5 de 56. Nos vídeos longos: Arma BR 43 de 239; Arma internacional 26 de 163; GT7 internacional 37 de 249 | alta |
| Live só dispara com **lançamento** (GTA 6) ou **evento** (GT World Finals, 24h de Spa) | Todos os outliers de live do PS5 BR são GTA 6 ("AO VIVO! PARTE 3"); no GT7 internacional, só World Finals | alta |
| **Nossas lives já estão acima da média das lives de Arma BR** | Mediana das nossas lives: 74 views, contra 43 do grupo Arma BR | média |
| **Os nossos vídeos longos são o ponto fraco** | Mediana dos nossos longos: 13 views; Arma BR: 28.734; Arma internacional: 126.523 | alta |

**Conclusão:** a live mantém a comunidade, mas o alcance vem do **vídeo longo editado a partir da live** (o "corte"). O maior ganho possível está no título e na capa desses longos.

## 2. Títulos

| Achado | Exemplos reais (ratio) | Confiança |
|---|---|---|
| **História com papel e risco**, não descrição da partida | "Defendi o Brasil contra uma Invasão Narco na Amazônia" (22×, 660 mil); "How 10 Civilians Paralyzed 2 Armies" (56×); "The Reality of Being a Soviet Pilot" (23×); "VIVI UMA VIDA REAL DENTRO DO ARMA REFORGER RP" (10×) | alta |
| **Um papel específico**: o sniper domina | "A Lone Sniper is Very Dangerous" (17×, 978 mil); "O Lugar mais ABSURDO para um SNIPER" (9×); "Lone Range Sniper is Lethal" (7×); "I Tried WARDOGS As A Real Life Sniper!" (12×) | alta |
| Cenário **brasileiro** funciona no BR | Amazônia, defender o Brasil, camisa da seleção | média |
| **Realismo e choque** | "O ULTRARREALISMO… me Deixou TRAUMATIZADO" (7×); "A Guerra Que TRANSFORMOU o Arma Reforger em um FILME!" (13×) | média |
| Os nossos longos **descrevem a partida** e citam a duração | "Combate na fronteira do Texas: 24 min de tiros e explosões", "23 min da noite em Texas Conflict…" | alta |
| GT7: **lista e curiosidade** | "Top 10 Most Sketchy Builds!" (19×); "Top 10 Most Underrated Cars!" (15×); números (89% × 69%), "!" (62% × 31%) e "\|" (51% × 24%) mais comuns nos outliers | alta |
| Live de jogo grande no BR: série numerada | "🔴 GTA 6 AO VIVO! PARTE 3…", "GTA VI - O Início de Gameplay #01 AO VIVO!" | média |
| O que **não** mudou o resultado no Arma | pergunta, emoji, caixa alta e jogo no começo: diferenças menores que 12 pontos | média |

## 3. Capas

**Arma Reforger: capas que crescem (leitura de 16 outliers)**
- Cena **de dia**, clara e natural (mato, selva, céu azul). Quase nenhuma é noite escura.
- **Um** assunto com um papel claro: sniper deitado, piloto ao lado do helicóptero, soldado com fuzil.
- **Uma palavra ou expressão grande**, de 1 a 3 palavras, em letra limpa branca ou amarela, no topo: "LONE SNIPER", "AMAZÔNIA", "VIDA REAL?", "SNIPER FANTASMA", "REALISMO EXTREMO".
- Detalhe que conta a história: distância ("500m", "1300M"), bandeira do Brasil, camisa da seleção.
- Pouca marca: logo pequeno do ARMA, quando aparece.

**As nossas capas (leitura de 16)**
- Quase todas iguais: o mesmo soldado, o pôr do sol, "FRONTEIRA EUA-MÉXICO" repetido.
- Letreiro de 2 a 3 linhas, mais selo (CORTE / AO VIVO / GAMEPLAY), barra de marca e logos PS5 + ARMA.
- Perfil objetivo: **mais escuras e com menos contraste que o nicho**. Brilho 62 × 85–87; contraste 62 × 75.

**GT7: capas que crescem**
- Foto realista de **um carro**, visto de trás em 3/4 ou de lado, de dia, em estrada, pista ou cidade.
- **Quase sem texto**; logo pequeno "PS5 Pro" no canto.
- Variação: comparação "Ferrari F50 vs F40", com lista curta de testes.
- As capas com mais texto aparecem entre os vídeos típicos, não entre os outliers. Peso do texto no topo: 0,06 × 0,13.

| Achado | Confiança |
|---|---|
| Arma: dia, um assunto com papel, 1 a 3 palavras grandes | alta (leitura visual, 16 de 16 com no máximo 3 palavras) |
| As nossas capas são escuras e repetitivas | alta (perfil objetivo + leitura visual) |
| GT7: carro em destaque, de dia, quase sem texto | alta |
| Cores quentes e saturação não separam outliers no Arma | média |

## 4. Horário e duração (sinal fraco)
- **Arma BR longos:** outliers publicados às 11h ou 16h; os demais, às 18h (Brasília).
- **Arma internacional:** 15h a 16h (manhã nos EUA).
- **GT7 internacional:** 15h.
- **Duração:** outliers de Arma internacional são mais curtos (24 × 38 min), e no Arma BR é parecido (20 × 23 min).
- Confiança: **baixa**, pelo número pequeno de outliers por hora.

## 5. Padrões candidatos (para `learned_patterns.yaml`)
Só viram base depois de vencer 3 experimentos no nosso canal.

| id | tipo | regra |
|---|---|---|
| `mercado:titulo_historia_papel` | title | Longo de Arma: "[eu/o papel] + ação com risco + lugar", ex.: "Um sniper sozinho segurou a fronteira do Texas". Sem duração em minutos. |
| `mercado:titulo_papel_sniper` | title | Quando a partida tiver sniper/luneta, o papel vai no título. |
| `mercado:capa_dia_um_assunto` | cover | Arma: cena de dia, um assunto com papel, 1 a 3 palavras grandes, sem selo, sem barra de marca grande. |
| `mercado:capa_mais_clara` | cover | Brilho e contraste perto da média do nicho (brilho ≥ 80 e contraste ≥ 72 no perfil objetivo). |
| `mercado:gt7_carro_sem_texto` | cover | GT7: um carro em destaque, de dia, quase sem texto, logo PS5 pequeno. |
| `mercado:gt7_titulo_lista` | title | GT7: lista ou comparação com número ("Top 5…", "X vs Y"). |
| `mercado:live_serie_numerada` | title | Lives: série com número da parte, quando for jogo novo ou evento. |

## 6. O que já foi corrigido no sistema (spec 018)
- O soldado e o GPNVG-18 só entram em capa de **Arma Reforger**.
- O GT7 tem um universo próprio, ajustado por este estudo. Jogo desconhecido recebe um universo neutro.
- A cena da capa vem do título antes do banco genérico (selva, fronteira, heli, blindado, noite, sniper; GT7: chuva, Nordschleife, drift, endurance).
- **Pesquisa de mercado:**
  - outlier pela mediana do canal;
  - lista fixa de canais por grupo;
  - multi-jogo (Arma e GT7);
  - vidIQ cobrado por tool no teto.
- Novas ordens: `desfazer capa` e `medir alcance` (CTR, assim que a API for ativada).

## 7. Próximos passos sugeridos (dependem do dono)
1. **Ativar a "YouTube Reporting API"** no projeto do Google (1 clique). Em ~2 dias chega o CTR de capa por vídeo.
2. **Depois de 13/12:** rodar a parte paga do vidIQ (≤ 300 créditos): outliers do nicho, `vidiq_title_thumbnail_wins` (trocas de título e capa que dobraram views) e nota das nossas capas.
3. **Testar os padrões candidatos nos longos:** nova capa clara e novo título com história em 3 a 5 longos, pela ordem `aplicar capas` / `aplicar otimização do vídeo`; o experimento de 7 dias mede o resultado.
4. Decidir se a capa da **live** passa para o estilo novo (dia, um assunto, 1 a 3 palavras) ou continua no estilo aprovado.
