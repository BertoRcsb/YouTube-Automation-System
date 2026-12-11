# Spec 001 — Live ponta a ponta no kernel LangGraph

> Fonte: plano aprovado em 2026-12-01 (cópia fiel; N3).

## Fase 1 — Spec

### Contexto e problema

Fatos da auditoria das sessões de 24 a 30/11 e do código:

- **`live finalizou` parou em 4 de 4 sessões** por falta de gravação local. Não houve derivados em 24/11 e 29/11. Em 25/11 e 27/11, o fluxo só seguiu porque o arquivo foi colocado à mão.
- **A frase `live finalizada` não é aceita** (`daily_commands.py:62`).
- **Encerrar, preparar e publicar exigem três ordens.** Nenhuma sessão gerou cortes ou gameplay.
- **Melhores momentos:** o fluxo diário escolhe por energia de cena e de áudio (`daily_media._activity_moments`). A transcrição está desligada, e os títulos saem genéricos. O kernel já tem detecção fundamentada em quadros, transientes de áudio, Whisper e IA de visão (`node_detect_markers` → `live_moment_detection`), mas roda isolado em `live-graph run`.
- **Descrição da live:** curta, como lista de fatos. O padrão aprovado é o editorial de cerca de 4,7 mil caracteres da live de 28/11.
- **Thumbnail:** o sistema só gera prompts.
- **`live ativa`:** casa a transmissão pela data local, o que falhou na sessão de 26/11. Os erros guardam só o nome da exceção.
- **Vídeo já enviado:** não há ordem para otimizar. Além disso, `vod_graph.build_publish_graph` → `_run_remote` está bloqueado pelo gate legado (`pipeline_commands.py:2072`).

### Objetivo

Com quatro ordens naturais, o canal recebe:

1. o melhor pacote de SEO e a thumbnail na live;
2. derivados (Shorts, corte e gameplay) dos melhores momentos, publicados de forma agendada e escalonada, sem intervenção manual;
3. a otimização máxima de qualquer vídeo próprio, numa única ordem.

### Requisitos funcionais

- **RF-01** — `preparar a live`:
  - gera pacote com título, descrição editorial de 4.500 a 5.000 bytes no molde de 28/11 e tags no orçamento de 500 caracteres;
  - gera a thumbnail;
  - entrega tudo como `READY_FOR_REVIEW`, sem escrita remota.
- **RF-02** — `live ativa`: aplica o pacote à única transmissão ativa do canal iniciada depois da preparação (inclusive após a meia-noite), com readback.
- **RF-03** — `live finalizada` (sinônimos: `live finalizou`, `a live finalizou`, `finalizei a live`):
  - encerra a sessão;
  - obtém o VOD do próprio canal;
  - detecta os melhores momentos;
  - renderiza Shorts, corte e gameplay;
  - gera metadados e thumbnails;
  - publica tudo agendado e escalonado.
  - Se for interrompida, rodar a ordem de novo retoma do ponto onde parou.
- **RF-04** — Agendamento:
  - Shorts: um por dia, às 20:00 BRT, a partir do dia seguinte;
  - corte: 12:00 BRT do dia seguinte;
  - gameplay: 12:00 BRT do dia posterior;
  - os slots ocupados são pulados;
  - os horários são configuráveis.
- **RF-05** — Thumbnail:
  - gerada por IA no padrão aprovado, a partir das duas referências;
  - varia gesto, enquadramento, clima, hora e cor a cada dia;
  - é rejeitada se ficar parecida demais com as últimas 5 capas.
  - Se a geração falhar, o sistema entrega o prompt exato ao dono. Não há capa automática feita com quadro do vídeo.
  - Sem arte válida, a live mantém a capa atual.
  - Sem arte válida, corte e gameplay ficam privados e sem agendamento até `anexar thumbnail`, que aplica a arte e agenda. Os Shorts não dependem da capa.
- **RF-06** — `otimizar o vídeo <id|link>`, numa ordem só:
  - vale para vídeo próprio privado, não listado ou público;
  - analisa o conteúdo real, pesquisa e prepara o pacote (título, descrição com capítulos, tags e thumbnail);
  - aplica pela API sem mudar a visibilidade.
- **RF-07** — A flag `--no-publish` em `live finalizada` para em `READY_FOR_REVIEW`.
- **RF-08** — Os passos registram a mensagem de erro, além do nome da exceção.

### Requisitos não funcionais

- **RNF-01** — Toda escrita remota tem snapshot, ordem no ledger, hash, readback e rollback, e é idempotente. Rodar de novo não duplica upload.
- **RNF-02** — IA dentro do teto diário já configurado:
  - texto: US$ 0,10 por dia;
  - imagem: no máximo 3 tentativas por família, com teste de cota antes.
- **RNF-03** — Nenhum dado é inventado. Títulos, descrições e tags precisam ser rastreáveis à transcrição, aos eventos ou à pesquisa.

### Fora de escopo

- Automação do YouTube Studio (vídeo relacionado, telas finais e comentário fixado continuam como tarefas manuais).
- Edição do vídeo original.
- Publicação em Instagram e TikTok.

### Pronto quando

- [ ] **CA-01** — `daily 'preparar a live' --session-id 2026-11-30-1`:
  - a descrição tem de 4.500 a 5.000 bytes, com as seções do molde, e termina em link, CTA e hashtags;
  - as tags respeitam 500 caracteres;
  - existe uma thumbnail gerada, ou o prompt de fallback foi impresso.
- [ ] **CA-02** — Teste: transmissão iniciada às 00:30 do dia seguinte à preparação casa com a sessão. Duas transmissões ativas bloqueiam.
- [ ] **CA-03** — `daily 'live finalizada' --session-id 2026-11-29-1 --no-publish`:
  - baixa o VOD `PKoe-4ItIHM`;
  - gera pelo menos 3 Shorts, 1 corte e 1 gameplay em `READY_FOR_REVIEW`;
  - títulos não genéricos;
  - agendamentos propostos;
  - zero escrita remota.
- [ ] **CA-04** — Teste com escrita simulada: a cadeia completa agenda os itens nos slots do RF-04. Um item sem arte fica privado e sem agendamento. Rodar de novo não cria upload.
- [ ] **CA-05** — Testes de `otimizar o vídeo`:
  - canal errado bloqueia;
  - sem fonte bloqueia;
  - readback divergente faz rollback;
  - mesmo hash não faz nada;
  - `privacyStatus` e `defaultAudioLanguage` são preservados.
- [ ] **CA-06** — `parse_order` aceita todas as frases e formatos de link: `watch?v=`, `youtu.be`, `/shorts/`, `/live/` e ID.
- [ ] **CA-07** — `pytest`, `make lint` e `make typecheck` verdes.

### Crivo da pesquisa

| Item | Classificação | Fonte |
|---|---|---|
| A detecção do kernel usa quadros, áudio, Whisper e visão | Fato | `live_nodes.py:146-235` |
| O grafo de publicação VOD está bloqueado | Fato | `pipeline_commands.py:2070-2072` |
| `DailyPublication` + `PublicationGateway` funcionam com readback | Fato | sessões de 25/11 e 27/11 verificadas |
| O yt-dlp baixa a própria live pública ou não listada sem cookies | Suposição. Vídeo privado precisa de `YTDLP_COOKIES` | `ytdlp_downloader.py:53`; fonte de 27/11 |
| Cota de imagem do Gemini e da OpenAI hoje | Desconhecido. Testar antes de gerar | memória de 18/11 |

Clarificações já respondidas:

- fonte = VOD do canal;
- publicação = agendada e escalonada;
- thumbnail = IA no padrão aprovado, com fallback de prompt;
- otimização = ordem única;
- kernel = LangGraph.

---


> **Nota (implementação, 2026-12-01)**: CA-01 "4.500–5.000 bytes" só é atingível quando o dono informa ao menos 2 `--detail` confirmados; sem eles o construtor preenche com seções fixas de voz + histórico próprio (≈3,4 kB) e **não inventa fatos** (RNF-03). O resultado reporta o tamanho.
