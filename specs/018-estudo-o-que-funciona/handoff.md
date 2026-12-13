# Handoff — spec 018 (2026-12-11)

## Feito
- **Estudo:** `estudo.md`, com 3.812 vídeos de 80 canais (Arma BR e internacional, GT7 BR e internacional, PS5 BR e internacional, 12 concorrentes do vidIQ e o próprio canal). Outlier = views ≥ 2× a mediana do canal; 720 outliers.
  - Dados em `storage/market/` (`channels.json`, `study-2026-12-11.json`, `analysis-*.json`, `thumbs/`).
- **Código (T1–T8):**
  - `channel_outliers.py`;
  - Reporting API + `learning/reach.py` (CTR em `channel_performance`, chaves `reach:*`; o contrato mantém exatamente 6 ledgers);
  - universo por jogo + `scene_from_title` + universo do GT7 pelos dados;
  - trava de jogo em `_auto_art`, `_optimize_art` e `_prepare_one` (GPNVG-18 só no Arma);
  - vidIQ cobrado por tool (`CreditBudgetGuard` + `CreditLedger`) com chamadas reais atrás de `VIDIQ_CREDITS=1`;
  - estudo multi-jogo;
  - ordens `desfazer capa <id>` e `medir alcance`, e o passo `alcance` dentro do `improve`.
- **Docs:** AGENTS.md e origins.md (ordens novas); skills `capas-que-funcionam` e `mercado-que-funciona` com os achados, espelhadas em `.hermes/skills/`.
- **Prévias (não aplicadas)** em `storage/previews/018/`:
  - GT7: um BMW M3 de trás em 3/4, pista molhada, sem soldado;
  - Arma: estilo aprovado de hoje, cena do título.

## Verificado
- Suíte unitária completa: **3.205 passaram, 5 puladas** (rodada pelo executor da T5/T7 depois de todas as mudanças). Ruff limpo nos arquivos novos e alterados; continuam só os 2 erros antigos de `test_daily_optimize.py`.
- Nenhuma imagem do Codex foi gerada pelos testes (28 antes e depois). As 2 prévias foram geradas pelo script do orquestrador.
- **Real:**
  - `vidiq_balance` = 0 (renova em 13/12 23:28 UTC); `vidiq_list_competitors` rodou de graça;
  - `medir alcance` → `API_DESATIVADA`, com o link de ativação;
  - coleta pública: ~1.200 unidades de cota (9 buscas + canais e playlists).

## Pendente
- **Dono:**
  - ativar a YouTube Reporting API: https://console.developers.google.com/apis/api/youtubereporting.googleapis.com/overview?project=697322053041
  - depois, `medir alcance` cria o job; o CTR chega em ~1–2 dias.
- **Depois de 13/12** (≤ 300 créditos):
  - `VIDIQ_CREDITS=1` + `estudar o mercado`;
  - `vidiq_title_thumbnail_wins` e nota das capas (`vidiq_score_thumbnail`).
- **Ajustes vistos nas prévias:**
  - `title_headline` em títulos longos do GT7 gera letreiro comprido (o estudo pede 1 a 3 palavras);
  - `scene_from_title` escolhe "noite" quando o título também tem "luneta/sniper" (o papel deveria vencer);
  - o clima não acompanha a cena do título.
- **Decisão do dono:** levar o Arma ao estilo que o estudo aponta (dia, um assunto, 1 a 3 palavras, mais claro) ou manter o estilo aprovado; testar os padrões candidatos em 3 a 5 longos.
- **Commit:** só com "pode commitar". Separar de novo as mudanças da outra sessão em `daily_commands.py` (`--agora`/`--republicar`).

## Adendo 2026-12-11 (tarde): teste do estilo do estudo, Hermes pesquisador e lives
- **Estilo `estudo_018` (T13–T16):**
  - dia claro, um soldado com papel, letreiro de 1 a 3 palavras (`short_headline`: papel > lugar > fato > pergunta), sem selo nem barra, logo pequeno;
  - óculos **abaixado** (o rebatido saiu como "tubos em pé" no Codex) e fuzil reto (regra no prompt e nos proibidos);
  - `preparar capas --videos ... --estilo estudo_018`;
  - perfil `thumbnail.estilo: estudo_018`, já ligado em `config/channel.yaml` (local): `preparar a live` passa a gerar a capa da live nesse estilo.
- **Aplicado no canal** (ordem do dono "aplicar capas"): 5eHz6PjGxaA (GUERRILHA!), AXZVU7RdySw (ARTILHARIA), Oz2FOZu9dDE (EVERON) e sg1wxADzIPA (PÔR DO SOL), todas VERIFIED.
  - Experimentos abertos para as 3 primeiras (`cover:estudo_018`); o último ficou sem base, com 0 views.
  - **1G5IxQvr4qY (CAOS!) recusado com 403** ("thumbnail can't be set"). Confirmado pelo dono: "Testar e comparar" ativo no Studio. O vídeo está em `storage/channel_inventory/hold.json` e o pacote foi guardado em `cover_packages/1G5IxQvr4qY/aguardando-teste/`, fora da fila. Quando o teste acabar, mover o pacote de volta para a pasta do vídeo, tirar do hold e rodar `aplicar capas`.
- **Hermes:**
  - `canal-estudo-semanal` (segunda 9h, com modelo): relatório em `storage/improvement/weekly/` e lições em `aprendizado-experimentos`;
  - `canal-pesquisa-mercado` (domingo 10h): `scripts/estudo_canais.py` + análise com visão; estudo em `storage/market/estudo-hermes-<data>.md` e lições em `mercado-que-funciona` e `capas-que-funcionam`.
  - As duas rodaram com sucesso em 2026-12-11 e só escreveram os arquivos permitidos. As lições foram espelhadas em `.claude/skills/`.
- **Títulos com história propostos** (não aplicados): ver a tabela da conversa. A recomendação é testar em outros vídeos, separados das capas.
- **Prévia de live** no novo estilo: `storage/previews/018/live_estudo.png` (FRONTEIRA).

## Adendo 2026-12-11 (noite): erros da preparação da live (Lote 6, T17–T21)
- **Causas e correções:**
  - Anthropic 401: chave de 23 caracteres (truncada). Fora da cadeia até o dono regravar com `<py> secrets set anthropic_api_key` no terminal.
  - Gemini: o SDK não estava instalado e `gemini-flash-latest` / `gemini-2.5-*` não existem mais para a conta. Instalado `google-genai`; padrão `gemini-3.5-flash` (código, `.env`, `.env.example`).
  - OpenAI: `gpt-5` descontinuado → `gpt-5.4-mini`. A conta continua **sem crédito (429)**: decisão do dono.
  - Provedores de texto **sem chave** (`src/infrastructure/ai/cli_text_providers.py`): `claude-cli` (`claude -p`) e `codex-cli` (`codex exec`). Cadeia padrão `claude-cli,codex-cli,gemini,openai`. O `claude -p` falhava dentro de uma sessão do Claude Code ("Credit balance is too low"): o provedor agora limpa `CLAUDECODE` e `CLAUDE_CODE_*` do ambiente do filho e mostra o motivo real da CLI.
  - Agendador do Hermes não enxergava o `codex` (PATH sem `/home/linuxbrew/.linuxbrew/bin`): os scripts em `~/.hermes/scripts/` e `scripts/hermes_melhoria_diaria.sh` exportam o PATH.
  - 1ª linha da descrição: `--primeira-linha`, senão o título do dono, senão o cenário (`daily_editorial.live_opening_line`).
  - `preparar capas` sem pacote e só "aguardando a imagem do Gemini" agora sai `AGUARDANDO_GEMINI`, não `FALHOU` (proposta do Hermes).
- **Ordem nova `diagnosticar ia`** e tarefa do Hermes **`canal-saude`** (todo dia 8h30): relatório em `storage/improvement/health/`; skill `saude-do-sistema` criada por ele e revisada.
- **Hermes, tarefas agora:** `canal-melhoria-diaria` (8h), `canal-saude` (8h30), `canal-pesquisa-mercado` (domingo 10h), `canal-estudo-semanal` (segunda 9h).
- **Live de hoje (2026-12-11-1)** preparada de novo: título da Opção A, 1ª linha com o título, `copy_source: llm`, capa EVERON conferida. Nada publicado; falta "live ativa".
- **Pendente (dono):** crédito da OpenAI; regravar a chave da Anthropic; ativar a Reporting API (CTR); "live ativa" com a transmissão no ar; "pode commitar".

## Adendo 2026-12-11 (noite, 2): Lote 7, o que ficou aberto, medição de 14 dias e textos naturais
- **Commit `ae134e0`** (specs 017 e 018, sem os arquivos da outra sessão). Este adendo ainda **não está commitado**.
- **OpenAI x ChatGPT Plus:** o Plus (até 17/12, cota de 5 em 5 horas) só vale pelo Codex CLI; a API não tem crédito. `openai` saiu das cadeias: `AI_TEXT_PROVIDERS=claude-cli,codex-cli,gemini`, `THUMBNAIL_IMAGE_PROVIDERS=codex,gemini` (código, `.env`, `.env.example`). `CODEX_PLAN_ENDS=2026-12-17` no `.env`: `diagnosticar ia` avisa a partir de 3 dias antes.
- **Chave da Anthropic:** 23 caracteres (`sk-ant-a…AA`): a colagem foi cortada antes do `secrets set` (ele grava o que recebe). Agora `diagnosticar ia` mostra `CHAVE_TRUNCADA` (só tamanho e prefixo) e `secrets set` avisa e pede confirmação para valor curto (`--force` no `--from-stdin`). Para regravar sem o prompt escondido, o dono usa `read -rs K; printf '%s' "$K" | .venv/bin/python -m src.interfaces.cli.main secrets set anthropic_api_key --from-stdin; unset K`. Prioridade baixa: a cadeia de texto já funciona sem ela.
- **Medição das capas:** janela de **14 dias** para `cover:estudo_018` (veredito em 2026-12-25), amostra mínima de 50 views (senão fica `aguardando` até 28 dias e fecha como `sem_amostra`) e relatório semanal por estilo (soma dos experimentos do mesmo padrão). Texto fixo: "estilo derivado de estudo (hipótese), não provado". Corrigida a seção "Experimentos" do script semanal (o veredito saía sempre vazio).
- **Textos naturais** (`src/application/services/natural_text.py`):
  - `check_natural` (rótulo de evento, "observado no jogo", limites, emoji, repetição), `short_variants`, `reel_caption` e o banco de reserva `HUMAN_BANK`, reescrito só com reações e perguntas neutras (as frases que afirmavam fatos saíram);
  - ligado ao título e à descrição do Short (`daily_seo.build_media_metadata`, `daily_media._metadata`; o `--titulo-short` do dono nunca é alterado) e ao letreiro da capa vertical (`daily_short_cover`: uma ou duas linhas equilibradas, nunca cortado);
  - ordem nova **`variar texto`** (5 variações pela cadeia de IA de texto, com aviso para conferir com o trecho);
  - skill **`texto-natural`** criada pelo Hermes, revisada e espelhada.
  - **Não ligado ainda:** a legenda do Reel (`social_commands._automatic_review`, `social_publication`) é da outra sessão (Instagram); `natural_text.reel_caption` e `check_natural(kind="legenda_reel")` estão prontos para ela chamar. Os títulos de "Corte" ainda saem com o rótulo mecânico.
- **vidIQ:** ordem nova **`estudar o vidiq`** (22 chamadas de 5 créditos, teto 300 no estudo, 70 por dia no ledger, cache de 24 h). Testada de verdade com saldo zero: `SEM_SALDO`, nada gasto. Tarefa do Hermes `vidiq-pos-renovacao`: **segunda 14/12 e terça 15/12 às 8h** (o ledger diário de 70 divide as 22 chamadas em dois dias). O resultado alimenta a consolidação de segunda às 9h.
- **Hermes, agenda:** `canal-melhoria-diaria` 8h · `canal-saude` 8h30 · `vidiq-pos-renovacao` 14 e 15/12 8h · `canal-pesquisa-mercado` domingo 10h · `canal-estudo-semanal` segunda 9h (agora com estilos, textos dos Shorts, vidIQ e intocáveis).
- **Estudo de canais** (`scripts/estudo_canais.py`) também para Shorts: folhas de contato e os 8 títulos de maior razão por grupo, classificados.
- **Pendente (dono):** regravar a chave da Anthropic; ativar a Reporting API (CTR); "live ativa" para a live de hoje; o teste do Studio da capa CAOS!; "pode commitar" para este adendo.
- **Pendente (código):** ligar a legenda do Reel (outra sessão); títulos de Corte; `variar texto` usa a IA de texto sem ver o trecho (só a descrição que o dono passa).

## Prompt de retomada
"Retome specs/018-estudo-o-que-funciona/handoff.md: estudo e código prontos; falta a Reporting API (dono ativa), o vidIQ pago depois de 13/12, os 3 ajustes das prévias e a decisão do estilo do Arma; commit só com 'pode commitar'."

## Adendo — Lote 8: correções da auditoria do canal (2026-12-11, noite)

**Feito**
- T29: `natural_text.is_detector_text`, tipo `titulo_longo` em `check_natural`/`short_variants`; `daily_optimize._best_moment` ignora descrição de detector e `validate_metadata` recusa texto de detector (70 testes verdes).
- T30: `preparar otimização do vídeo <id> --so-titulo --title "..."` (`prepare_title_only`: só o título muda; descrição, tags e capa ficam; descrição atual com 300+ caracteres como evidência) e limite de tempo da análise (`OPTIMIZE_ANALYSIS_TIMEOUT_S`, padrão 900). `variar texto --tipo titulo_longo`.
- T32: letreiro natural das capas do estilo `estudo_018` (`config/knowledge/letreiros_por_video.yaml` → tabelas → IA → banco; nunca "as duas palavras mais longas").
- Suíte completa: 3.431 passed, 5 skipped.

**Aplicado no canal (ordem do dono: "Aplicar os dois", 2026-12-11 ~21:10 BRT)**
- Títulos (VERIFIED, leitura de volta igual, públicos; descrição, tags e capa intactas): `sswNFnmWuRM`, `jZ84XJDh_00`, `VB27fkLBLQw`.
- Capas `estudo_018` com letreiro do dono (dhash 0–1/256 na leitura pública): `IIlNAPaNtqA` MILSIM DE VERDADE, `THgi8Bw-tHI` MILSIM NO CONSOLE, `FJLg3XSqW9Y` REALISMO COM MODS, `BSbaTt_8j3Y` SOB ATAQUE NO TORREÃO.
- **Experimento das 4 capas NÃO abriu** (`SEM_DADOS`: vídeos sem views na linha de base). O teste do estilo continua medido só pelos 3 vídeos antigos (`5eHz6PjGxaA`, `AXZVU7RdySw`, `Oz2FOZu9dDE`, veredito ≥ 2026-12-25). Os 4 novos entram no acompanhamento por views do canal, sem veredito formal. Os 3 títulos não abrem experimento (descanso de 28 dias, sem mexer na capa deles).

**Pendente**
- Commit do Lote 8 (precisa de "pode commitar"; não tocar nos arquivos da outra sessão nem nos trechos dela em `daily_commands.py`).
- `daily_commands.py` ~1093/1163/1393 usa `short_headline` sem o letreiro novo (caminhos de Short/estilo; avaliar se devem usar `estudo_letreiro`).
- Short `ngPXlF4IoDc` (metadados da live por engano) e `GGw7KYozOEg` (título proposto "Pego o carro rapidão pra dar apoio, tá vindo muito inimigo em Everon"): falta caminho de só-título para Short (hashtag no título é recusada pelo validador de `titulo_longo`).
- `validate_metadata` checa a descrição inteira: capítulos com rótulo de classificador podem recusar uma otimização completa.
- Live de hoje: aguardando "live ativa" com a transmissão no ar.

## Adendo — Lote 9: live de 2026-12-11, leitor de cenas e texto de cada Short (2026-12-12)

**Feito**
- `live finalizada` da sessão `2026-12-11-1` (live `uRBxCpzecm4`) terminou, mas sem Shorts: o leitor de cenas (Qwen2.5-VL, `llama-mtmd-cli`) não estava instalado, então nenhuma live desde 2026-12-04 tinha eventos (`semantic_events` vazio). Tentativas anteriores foram cortadas pelo meu `timeout` e, na virada do dia, uma delas processou por engano a sessão antiga `2026-12-05-3` (nada publicado; sem trechos elegíveis); a correta foi forçada com `--session-id`/`--live-id`.
- Instalado (autorizado pelo dono): `llama.cpp` 1.1.1 (Homebrew), `Qwen2.5-VL-3B-Instruct-Q4_K_M.gguf` (1,93 GB) e `mmproj-Qwen2.5-VL-3B-Instruct-Q8_0.gguf` (0,84 GB) em `~/models/qwen2.5-vl-3b/`; `DAILY_QWEN_BIN/MODEL/MMPROJ` no `.env` local (backup `scratchpad/env.bak6`). Cada janela leva ~125–135 s de CPU (limite do sistema: 150 s).
- Testes de acerto (quadros conferidos à mão): 3 trechos calmos sem evento (certo), 1 combate confirmado. `preparar os shorts --reabrir` analisou 18 janelas e gerou 2 Shorts de 15 s (`149cec22b54b23b0e3c8`, `9c587cbf02bae3c8c4c9`), só locais (`READY_FOR_REVIEW`; faltou 1 para a meta de 3).
- T33: ordem `ajustar texto do short <candidate_id> --titulo-short "<gancho>" --descricao "<texto>"` (local; recusa rótulo de detector, candidato já autorizado, título > 100). Aplicada nos 2 Shorts: "Ele apareceu na minha frente na neve de Everon" e "A barraca verde escondia mais do que eu pensava", com descrições sem rótulo (`text_source: dono`).

**Pendente**
- O dono ainda precisa assistir aos 2 Shorts com áudio; só publicam com a frase "publicar".
- Os Shorts saem em 16:9 no meio do quadro vertical, com faixas pretas; confirmar se é o padrão dos Shorts já publicados.
- A descrição automática de Short ainda começa pelo rótulo do detector ("Combate observado no jogo") quando não passa por `ajustar texto do short`; avaliar corrigir em `daily_seo`.
- Os capítulos da live (`media/chapters.txt`) estão fracos (frases soltas de fala); não aplicar como estão.
- `live finalizada` não avisa quando a sessão certa muda de estado depois da meia-noite (escolheu a live antiga); proteger o seletor de sessão.
- Arquivos baixados da sessão antiga `2026-12-05-3` (3,7 GB em `source/`) continuam no disco.
- Commit do Lote 9 (precisa de "pode commitar"; `daily_commands.py` com os trechos da outra sessão fora).

## Adendo — Lote 10: `iniciar` e `finalizar` (2026-12-12)

**Feito**
- `iniciar` = `live ativa` com conferência prévia (`daily_preflight.start_preflight`: sessão aberta, idade, pacote, capa, disco, leitor de cenas, IA de texto); bloqueio para sem escrever; `iniciar --so-checar` só confere (simulado na sessão `2026-12-11-1`: único bloqueio, corretamente, "sessão já encerrada"; leitor, disco e IA OK).
- `finalizar` = `live finalizada` com resumo (`daily_finish_summary`) gravado em `resumo.md` na pasta da sessão; falha no resumo não derruba a finalização (`resumo_erro`).
- Correção da causa do engano de 2026-12-12: `DailySessionStore.select(purpose="finish")` agora considera as sessões abertas e as recuperáveis (`FAILED_RECOVERABLE` + `LIVE_FINISHED`), escolhe a mais nova e recusa uma com mais de 3 dias sem `--session-id`.
- Documentos: AGENTS.md, origins.md, docs/COMECE_AQUI.md e a skill canal-diario citam as frases novas; as travas são as de `live ativa`/`live finalizada` (só com a frase do dono na mensagem atual).

**Pendente**
- Nenhuma execução real de `iniciar`/`finalizar` ainda (próxima live).
- O fallback antigo do `select` ("a mais nova encerrada" quando nada é elegível) não passa pela checagem de 3 dias.
- `--so-checar` sai com código 0 mesmo bloqueado; só `iniciar` sem a flag sai com erro.
- Docstring/`--help` do `daily` ainda não citam as frases novas.
- Commit do Lote 10 (precisa de "pode commitar"; `daily_commands.py` com os trechos da outra sessão fora).

## Adendo — Lote 11: Shorts de hoje, capas dos Reels e trava da data (2026-12-12)

**Feito**
- `publicar` dos 2 Shorts da live de 2026-12-11 foi bloqueado por "source live actual_start does not match the session local_date" (live preparada no dia 11 e iniciada às 00:25 do dia 12). Por ordem do dono ("contorne essa regra do dia"), a trava em `daily_publication.py` passou a aceitar o dia seguinte quando é a mesma live da sessão (`state["live_id"]`), o início é posterior a `created_at` e a live já passou nas checagens de dono e encerramento; qualquer outro desencontro continua recusado (3 testes novos). Shorts agendados: `IaTNZ2AnewE` (13/12 12h) e `bVKdoIW2arI` (14/12 12h), com capa aplicada.
- Reels: "todos eles devem ter capas". Os 7 Shorts recentes ganharam capa (arte Codex 9:16 + letreiro) embutida como primeiro quadro do vídeo e foram reagendados pelo lote (`publicar lote nas redes --republicar`, 1 a 2 por dia, 12h e 19h, 12 a 15/12). O primeiro saiu em 2026-12-12 19:04 BRT com a capa correta como capa pública (conferido na página do Reel).

**Pendente**
- Definir no Studio o vídeo relacionado de `bVKdoIW2arI` (tarefa manual; sem automação do Studio).
- Conferir a capa pública dos próximos Reels quando saírem.
- `daily_publication.py` tem 2 erros de ruff antigos (I001 e F841 na linha ~557), fora do escopo.
- O agendador local `scripts/social_loop.sh` (outra sessão) falhou por mais de 400 vezes com "Legenda inválida" entre 2026-12-11 e 12-12 (revisão automática com mais de 5 hashtags); voltou a processar com a revisão explícita.
