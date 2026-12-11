# Plano 002 — Live → derivados → publicação sem parada
Spec: [spec.md](spec.md) · Data: 2026-12-01

## Resumo técnico

A spec 002 não cria fluxo novo. Ela fortalece o que a 001 entregou:

- a pesquisa deixa de falhar em silêncio;
- o pacote de SEO ganha um núcleo de termos único e um gate de título;
- o pós-live passa a usar a detecção do kernel e os trechos do dono via `markers.json`;
- a agenda aceita vários horários por formato;
- a thumbnail compõe os logos oficiais no gabarito das referências;
- o render sobe de qualidade;
- os Shorts geram um pacote local para as redes.

Nenhuma dependência nova.

## Contexto técnico

- **Linguagem e runtime:** Python 3.14 em `.venv`. Orquestração no LangGraph (`src/application/graphs`).
- **Integrações:**
  - YouTube Data API v3, via `DailyPublication` e `PublicationGateway`;
  - yt-dlp;
  - FFmpeg/ffprobe;
  - Whisper local, via `_make_transcriber` do kernel;
  - Gemini/OpenAI para imagem, por `daily_art`.
- **Estado:** `DailySessionStore` (`storage/live_sessions/<sessão>/daily.json`), seis ledgers e `OrderLedger`.

## Gates da constituição

| Artigo | Atende? | Observação |
|---|---|---|
| I Spec primeiro | ✅ | esta spec |
| II Permissão | ✅ | as ordens autorizadoras não mudam; `--trecho` e `--cenario` não autorizam escrita |
| III Evidência | ✅ | cada CA com teste, ffprobe ou readback |
| V Arquitetura | ✅ | só o grafo de publicação toca o YouTube; os nós embrulham serviços existentes |
| VI Operação | ✅ | `thumbnails.set` em Short passa pelo mesmo snapshot, readback e ledger |
| VIII Custo | ✅ | Whisper local; imagem com teto de 3 tentativas; render mais lento só custa CPU |
| IX Simplicidade | ✅ | reaproveita `markers.json`, `_media`, `assign_slots` e `compose_final` |

## Arquitetura (o que muda)

```
preparar a live
  _research ──(falha)→ retry 1× → research_status + erro com mensagem      [RF-01]
  build_live_metadata → term_core(research, own_history, context)          [RF-02]
                      → title_candidates → title_gate                       [RF-04]
                      → description editorial (+ cenário como fato)         [RF-03]
  generate_daily_art → compose_final(layout gabarito + logos oficiais)      [RF-08]

live finalizada  (build_post_live_graph)
  finish → fetch_vod(melhor resolução) → write_markers(--trecho)           [RF-06, RF-11]
        → detect_markers (kernel, Whisper on) ─ vazio → _activity_moments  [RF-05]
        → prepare_media(render slow/crf16, fps=fonte)                       [RF-11]
        → short_cover (quadro + manchete)                                   [RF-09]
        → social_pack (_media → social/)                                    [RF-10]
        → publish (assign_slots multi-horário) → readback                   [RF-07, RF-12]
```

## Mapa requisito → solução

| Req. | Como | Componente |
|---|---|---|
| RF-01 | `_research`: guardar `error_message` e o traceback (últimas 5 linhas). A nova tentativa (1×) repete **só** `collect_daily_research`, nunca `enrich_market_analysis`, que é IA paga (constituição VIII). Propagar `research_status`, `error_message` e `attempts` para `report`. A CLI lê `report.research_status` e imprime o aviso em stderr antes do JSON. | `daily_workflow.py:325-349`, `daily_commands.py` |
| RF-02 | Nova função `term_core()`: une `keywords` ranqueadas, `tags_core` do template, termos dos títulos próprios de melhor desempenho e camadas de modo e nicho de `config/knowledge/youtube_seo.yaml` (nova seção `niche_layers`). Título, tags e o "Procurando por" da descrição consomem a mesma lista. **Termo** = frase normalizada (casefold, sem acento) da lista `term_core`. `term_coverage` = todo termo do `term_core` presente no título aparece nas tags e na descrição. **Guarda de modo:** a camada `modo` só entra se casar com `context.mode` ou com o perfil do jogo; PVP vs PVE segue o texto já aprovado ("curte PVP? testa o nosso PVE"), sem afirmar o modo que não é o da sessão. | `daily_research.py` (`build_live_metadata`), `daily_seo.py` | `daily_research.py` (`build_live_metadata`), `daily_seo.py` |
| RF-03 | `parse_order` reconhece `o cenario de hoje e (.+)`, e existe a opção `--cenario`. Ambos gravam `context.scenario` e anexam o texto a `description_details`. | `daily_commands.py`, `daily_workflow.py` |
| RF-04 | O agente de texto (`daily_agents.py`, dentro do teto de US$ 0,10/dia) gera 5 títulos a partir dos 10 melhores títulos próprios e dos concorrentes. O `title_gate` rejeita: regex do template, similaridade com as últimas 5 lives acima de 0,8 e termo principal fora dos primeiros 40 caracteres. Sem provedor (ou se todos os 5 forem rejeitados), usa o template com variação, marcado `title_source=template` e `title_gate=false`. Isso **gera aviso e não bloqueia**, para não travar a live. | `daily_agents.py`, novo `daily_title.py` |
| RF-05 | `daily_media._rank_short_moments`: trechos do dono, depois `_segments` (fala do Whisper com picos visuais), depois `_activity_moments`, descartando sobreposição de 50% ou mais. `prepare_media` passa `enable_whisper=True`. `owner_segments` não entra no hash do cache de análise. | `daily_media.py`, `daily_workflow.py` |
| RF-06 | `--trecho` → `parse_segments` (15 a 175 s) → `DailyWorkflow.set_owner_segments` → `context.owner_segments`. Trecho fora da duração bloqueia só os Shorts. | `daily_commands.py`, `daily_workflow.py`, `daily_media.py` |
| RF-07 | O YAML aceita `times: ["12:00","20:00"]` além de `time`. `assign_slots` é reescrito para percorrer uma sequência ordenada de `(dia, horário)` a partir de `start_offset_days`. Um slot ocupado ou vencido avança para o **próximo horário** (12:00 ocupado → 20:00 do mesmo dia), não para o dia seguinte. As outras regras mudam para `cuts.time: "17:00"` e `gameplay.time: "17:00"`. | `publication_schedule.py:43-55`, YAML |
| RF-08 | Primeiro, medir as duas referências: um script em `scripts/measure_thumbnail_layout.py` marca as caixas uma vez e grava o YAML, revisado à mão. Depois, `compose_final` ganha um gabarito (`config/knowledge/thumbnail_layout.yaml`) medido nas referências: caixas de logo, manchete, "AO VIVO" e rodapé em coordenadas relativas, fonte Anton ou Bebas com textura grunge. Os logos vêm de `assets/branding/logo_ps5.png` e `logo_arma_reforger.png`, verificados por hash. Sem os arquivos, `official_logos_verified=false`. | `daily_art.py`, novo YAML |
| RF-09 | `short_cover`: escolhe o quadro de maior nitidez (variância do Laplaciano) dentro do trecho, aplica a manchete no estilo Short e o rodapé, e gera JPEG com menos de 2 MB. O pacote do Short recebe `thumbnail_path` e `thumbnail_sha256`, e o caminho de derivados que já existe (`publish_candidate`, `daily_publication.py:810-822`) aplica `set_thumbnail` com readback. Hoje uma recusa devolve `PENDING`. Para Short, 4xx em `set_thumbnail` passa a marcar `short_cover.applied=false` e registrar a tarefa manual, mantendo o Short publicado. | `daily_art.py`, `daily_publication.py:669-830` |
| RF-10 | `daily_social_pack.py` **não** reusa `_media`, que exige `cover_ms` e devolve o próprio arquivo sem copiar. O módulo faz sempre um recode explícito do render do Short para `social/<candidate_id>.mp4`: `libx264 -preset slow -crf 17 -r <fps da fonte> -pix_fmt yuv420p`, AAC 48 kHz a 192k, `+faststart`. Valida com ffprobe (9:16, h264/aac, FPS) e grava `social/<candidate_id>.json` com as legendas de IG e TikTok, ambas com até 2.200 caracteres. | novo `daily_social_pack.py` |
| RF-11 | Corte e gameplay: `_render_linear` passa a `-preset slow -crf 16 -profile:v high`, AAC a 48 kHz e 256k, com timeout ×60. FPS e resolução já seguem a fonte. Short: sem mudança (já usa `slow`, CRF 14, `honest_graphic` e sem ampliação). VOD: `download_vod` já usa `bv*[height>=720]+ba`, sem teto. O bitrate fica só registrado (com CRF, não é gate). | `daily_media.py` |
| RF-12 | `daily_workflow.publish` envolve cada candidato em try/except. A falha vira `FAILED_RECOVERABLE` no item, com `error_message`, e não interrompe os demais. A retomada pula `SCHEDULED/VERIFIED` (filtro já existe em `daily_graph.py:121-125`), e a claim e o `OrderLedger` impedem um segundo upload. Há teste unitário de idempotência com o gateway falso. | `daily_workflow.py` (`publish`), `daily_graph.py` |
| RF-13 | `parse_order` já aceita `otimizacao maxima do video`. `daily_optimize` passa a gerar a arte com `daily_art` (família de cortes/gameplay) e incluir `thumbnail_path/sha256` no pacote. `apply_optimization` (`daily_publication.py:596`) aplica `set_thumbnail` depois dos metadados, com snapshot e readback. Validação real em 1 vídeo. | `daily_commands.py:96`, `daily_optimize.py`, `daily_publication.py` |

## Decisões (ADR resumido)

- **D-01 (revisada na implementação)** — Os momentos vêm da análise do `daily_media` (Whisper local + picos visuais), não do `node_detect_markers` do kernel. O kernel amostra só 20 quadros numa live de 3 h, manda quadros ao Gemini (cota que falhou em 01/12) e transcreveria tudo de novo. A análise do `daily_media` já tinha a lógica de fala, mas estava desligada e atrás da energia de cena. Constituição IX e VIII.
- **D-02** — Agenda multi-horário no YAML (`times`), em vez de criar formatos "shorts_noon" e "shorts_night", que duplicariam a lógica.
- **D-03** — Redes só com pacote local. O publisher direto continua no repositório, sem ser chamado (decisão do dono). Os motivos: auditoria do TikTok e custo de configurar Meta e bucket.
- **D-04** — Capa de Short por quadro do próprio trecho mais manchete. A capa por IA para Shorts foi descartada por custo e cota. A regra "nunca capa de frame" da spec 001 vale para live, corte e gameplay, não para Short.
- **D-05** — `otimização máxima` **sempre troca a thumbnail** (decisão do dono, 2026-12-01). A arte é gerada por `daily_art` no padrão das referências e aplicada por `set_thumbnail`, com snapshot da capa anterior e readback. Se a geração falhar, a capa atual fica e o prompt é entregue. A T014 atualiza o `origins.md:69`, que hoje diz "nunca altera a thumbnail".
- **D-07** — Capa de Short é opcional: o Short não depende dela (`origins.md:123` continua valendo). Uma recusa da API não bloqueia a publicação.
- **D-06** — Qualidade: CRF 16 com `slow` gasta mais CPU e tempo, mas mantém a nitidez depois da recompressão do YouTube. O GPU encoder foi descartado por não ter sido validado no WSL.

## Riscos e mitigação

| Risco | Prob. | Impacto | Mitigação |
|---|---|---|---|
| Whisper lento numa live de 3 h | média | atraso no pós-live | modelo `small` e transcrição só das janelas candidatas |
| `thumbnails.set` recusado em Short | média | sem capa | o item segue e vira tarefa manual (RF-09) |
| Logos oficiais ausentes | alta (hoje) | capa diferente das referências | `official_logos_verified=false` e aviso; o dono fornece os PNGs |
| Render `slow` estoura o timeout | baixa | falha no item | timeout proporcional já existe; aumentar o fator para 60 |
| Cota da YouTube API (uploads de 1.600 unidades) | média | publicação parcial | itens independentes e retomada (RF-12) |

## Estratégia de verificação

- **Unitários:**
  - CA-01, CA-03 e CA-05: pesquisa, gate de título e agenda;
  - parsing de `--trecho` e `--cenario`;
  - `term_coverage`;
  - gabarito de layout (CA-06).
- **Integração com escrita simulada:** cadeia completa com `FakeYouTube`, para CA-04 sem rede, CA-07 e CA-10 (idempotência).
- **Real, na ordem:**
  1. `live finalizada --no-publish` da live de 01/12 (CA-04, CA-08 e CA-09);
  2. com a ordem do dono, a mesma sem `--no-publish` (CA-10);
  3. `otimização máxima` em 1 vídeo (CA-11).

## Exceções à constituição

Nenhuma.
