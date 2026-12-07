# Tarefas — Spec 007

Regras para todas as tarefas:

- Este arquivo prevalece sobre `research/desenho-revisado-por-area.json`. O JSON traz o desenho dos arquitetos (com caminho:linha) e as correções dos revisores; os ids entre parênteses apontam para ele.
- Primeiro o teste que falha, depois o código. Sem rede nos testes. Sem dependência nova.
- Editar só os arquivos da própria faixa. Precisou de outro arquivo: parar e relatar.
- Comando de teste: `PYTHON_KEYRING_BACKEND=keyring.backends.null.Keyring python3.14 -m pytest <arquivos> -q --no-cov -p no:cacheprovider`.
- Nunca chamar YouTube, vidIQ ou provedor de IA; nunca rodar ordens contra sessões reais; nunca commitar.

Faixas sem arquivo em comum (rodam em paralelo): **A** T1 · **B** T2 · **C** T3 · **D** T5 → T9 → T10 · **E** T7 → T8 → T4 → T11. Depois: **F** T12.

## Lote 1 — Fundação

- [ ] **T1** `[RF-01]` `[P]` (F3a) Testes não gravam no storage real.
  - `src/application/use_cases/analytics/collect_analytics.py`: `execute(..., storage_path: str | None = None)`, resolvido como `storage_path or os.getenv("STORAGE_PATH", "./storage")`.
  - `tests/conftest.py`: fixture de sessão, automática, que aponta `STORAGE_PATH` para uma pasta temporária.
  - `tests/unit/test_collect_metrics.py`: os cinco testes que chamam `execute()` sem pasta passam a usar `tmp_path`; teste novo `test_default_storage_follows_storage_path_env`.
  - Sem ganchos de hash no conftest. Relatar outros testes que gravem em `storage/` por padrão, sem corrigir fora do escopo.
  - Pronto quando: o SHA-256 de `storage/learning/*.json` é igual antes e depois de rodar `tests/unit/test_collect_metrics.py`.

- [ ] **T2** `[RF-02]` `[P]` (F1a, F1b, F1c) Login persistente do vidIQ.
  - `src/infrastructure/vidiq/token_storage.py`: `set_tokens` grava também `obtained_at` (epoch) e, se o token novo vier sem refresh token, mantém o anterior; novo `async token_expires_at() -> float | None` (`obtained_at + expires_in`, ou `None`). `get_tokens` continua devolvendo `OAuthToken`.
  - `src/infrastructure/vidiq/settings.py`: `token_url` (variável `VIDIQ_TOKEN_URL`; padrão `<mcp_url>/token`).
  - `src/infrastructure/vidiq/oauth.py`: `async refresh_stored_tokens(secret_provider, settings, *, force=False, http_client=None) -> str` devolvendo `FRESH`, `REFRESHED`, `NO_REFRESH_TOKEN` ou `FAILED`. Renova quando faltar menos de 5 minutos, quando não houver data ou com `force`. Só faz POST se a URL for https e do mesmo host do MCP. Corpo: `grant_type=refresh_token`, `refresh_token`, `client_id`, `resource=<mcp_url>`. Não segue redirecionamento. Falha não apaga o token guardado. Nunca registra token nem corpo de resposta. Uma trava de arquivo evita duas renovações ao mesmo tempo (sem importar camada de aplicação na infraestrutura).
  - `src/infrastructure/vidiq/mcp_client.py`: `connect()` chama a renovação antes de montar o provider e nunca levanta por causa dela; `call_tool` e `list_tools` repetem uma única vez, com renovação forçada e reconexão, só em falha de autenticação (`VidIQAuthRequiredError` ou HTTP 401). Timeout não repete.
  - Testes: `tests/unit/test_vidiq_integration.py` (storage), novos `tests/unit/test_vidiq_oauth_refresh.py` (`httpx.MockTransport`) e `tests/unit/test_vidiq_mcp_reconnect.py` (sessão falsa).

  - T2b (acréscimo de 2026-12-06, pedido "fazer tudo o que for possível"): `connect()` que recebe recusa de autenticação sem `force_refresh` e sem login interativo renova uma vez, à força, e conecta de novo; se a renovação falhar, devolve `VIDIQ_AUTH_REQUIRED` sem repetir. Cobre o relógio atrasado do WSL2 depois de suspensão (token vencido que a data guardada ainda chama de fresco). Testes: `test_connect_with_a_token_that_looks_fresh_but_is_refused_renews_it_once` e `test_connect_refused_with_a_dead_refresh_token_asks_for_login_after_one_renewal`.

- [ ] **T3** `[RF-03]` `[P]` Teto de IA padrão. `src/application/services/daily_agents.py` `_daily_budget_cents()`: sem variável ou com valor inválido devolve `10.0`; `UNLIMITED` continua ilimitado. Teste no arquivo de testes de `daily_agents` existente.

- [ ] **T4** `[RF-04]` (C3a, só a parte do idioma) Pacote novo de derivado declara `default_language` e `default_audio_language` com o idioma do perfil (`pt-BR`). Onde: montagem do pacote em `src/application/services/daily_workflow.py` (`publish`). Não mexer em pacotes já registrados. Teste: `tests/integration/test_daily_workflow.py::test_new_derivative_package_declares_pt_br`.

- [ ] **T5** `[RF-05]` (P3a) Transcrição em português. `src/application/services/daily_media.py`: incluir `language` em `_ANALYSIS_KEY_FIELDS`; em `_analysis`, definir `context["language"]` (prefixo do idioma do perfil, padrão `pt`) antes de calcular a chave, garantindo que chegue ao analisador. Conferir import circular. Teste em `tests/unit/test_daily_media_service.py`: o analisador recebe `language == "pt"`; cache sem idioma é refeito uma vez; cache com `pt` é reaproveitado.

- [ ] **T6** `[RNF-05, CA-14]` (F3b, depois de T1; feito pelo orquestrador) Limpeza única de `storage/learning/video_performance.json` e `channel_performance.json`: listar antes, copiar para `storage/backups/learning-<UTC>/`, remover só chaves `vid_*`, `vid1`, `vid2`, `explicit_*` e as do canal falso `11111111-…`; mover as pastas de fixture de `storage/analytics/`. Pronto quando: os seis arquivos de aprendizado continuam existindo, o backup restaura byte a byte e não sobra nenhuma dessas chaves.

## Lote 2 — Cadência, Shorts e abertura

- [ ] **T7** `[RF-06, RF-07]` (P2, F2b reduzido) Política do pós-live e teto diário.
  - `config/knowledge/publication_schedule.yaml`: `post_live: {formats: [shorts], shorts_per_live: 1}` e `shorts.max_per_day: 1`, com comentário citando a decisão de 2026-12-06.
  - `src/application/services/publication_schedule.py`: `post_live_policy(schedule=None) -> {"formats": tuple, "shorts_per_live": int | None}`; sem a chave devolve os três formatos e `None`; formato desconhecido levanta `ValueError`. `assign_slots` respeita `max_per_day` opcional: o dia local está cheio quando a quantidade de horários ocupados daquele dia que coincidem com os `times` do formato atinge o teto.
  - `src/application/graphs/daily_graph.py`: `node_media` e `node_publish` usam os formatos da política e `node_media` repassa `shorts_per_live`. A constante `DERIVATIVE_FORMATS` continua como padrão.
  - `src/application/services/daily_workflow.py`: `prepare_media(..., shorts_limit: int | None = None)`; quando informado, entra no contexto passado a `prepare_daily_media` na chave `shorts_limit` (inteiro). Sem o parâmetro, o contexto fica igual ao de hoje.
  - Ordens manuais (`preparar os cortes`, `preparar a gameplay`, `publicar`) não mudam.
  - Testes: `tests/unit/test_publication_schedule.py`; `tests/unit/test_daily_graph.py` (com a política só Shorts; sem a chave `post_live` saem os três formatos); um teste de que `shorts_limit` chega ao contexto de `prepare_daily_media`.

- [ ] **T8** `[RF-08]` (F2a) Horários.
  - `daily_graph.py` `_publish_in_slots`: o horário anterior só é reaproveitado se estiver pelo menos `MIN_LEAD` à frente; senão o item recebe horário novo.
  - Opcional — `src/application/services/daily_workflow.py` (ramo de sessão já limpa em `publish`): sem `--privacy` nem `--publish-at` explícitos, um item público sem horário devolve `PENDENTE` com motivo `SEM_SLOT_FUTURO` em vez de publicar na hora. Se esse ramo se mostrar arriscado, entregar só a correção do `_publish_in_slots` e relatar; se for entregue, precisa de teste próprio.
  - `publicar --privacy public` e `--publish-at` explícitos não mudam.
  - Testes: `tests/unit/test_daily_graph.py::test_stale_previous_slot_is_reassigned` e regressão do caminho explícito.

- [ ] **T9** `[RF-09]` (P3b) Short do dia.
  - `src/application/services/daily_media_limits.py`: `AUTO_SHORT_MIN = 15.0`, `AUTO_SHORT_MAX = 45.0`.
  - `daily_media.py`: limite = `context.get("shorts_limit") or SHORTS_LIMIT`; `shorts_limit` entra em `_SELECTION_ONLY_CONTEXT`. Entre os momentos automáticos confirmados, escolher por pontuação decrescente (hoje é ordem cronológica). Janela automática: início 1 s antes do evento, duração presa a 15–45 s. Trechos do dono e cenas revisadas continuam como estão e entram primeiro.
  - Sem `shorts_limit`, o comportamento atual (até 5) permanece e os testes existentes passam.
  - Testes em `tests/unit/test_daily_media_service.py`.

- [ ] **T10** `[RF-10]` Abertura na gameplay escolhida pelo dono.
  - `src/interfaces/cli/daily_commands.py`: opção `--abertura HH:MM:SS-HH:MM:SS`, válida só junto de `--gameplay`; duração de 8 a 15 s; pode sobrepor os trechos. Gravar na sessão com o método que já existe, sem editar `daily_workflow.py`: `workflow.set_owner_cuts(selected, [[{"start_s": ..., "end_s": ...}]], key="owner_gameplay_opening")`.
  - `daily_media.py`: `owner_gameplay_opening` entra em `_SELECTION_ONLY_CONTEXT`; a abertura é lida de `context["owner_gameplay_opening"][0][0]`; `_owner_cut_moments` (ramo de gameplay) a põe como primeiro segmento, fora da checagem de sobreposição; a soma com a abertura não passa de `GAMEPLAY_MAX`; capítulos começam com `00:00 Abertura` e os demais deslocam.
  - Se o render ou os capítulos pressupõem segmentos ordenados e sem repetição de forma cara de mudar, parar e relatar o ponto exato.
  - Testes: `tests/unit/test_daily_commands.py` e `tests/unit/test_daily_media_service.py`.

- [ ] **T11** `[RF-11]` (C4, P3d) Tarefas do Studio.
  - `src/application/services/daily_studio.py`: função pura que monta, para cada Short publicado, a tarefa "Vídeo relacionado" (link de edição do Short e vídeo alvo). Alvo: o candidato `gameplay` publicado mais recente entre as sessões; sem ele, a live de origem, como hoje.
  - `daily_workflow.py` (`publish`): chave nova e aditiva `tarefas_studio` no resultado. O pacote e o hash não mudam. Não editar `daily_commands.py`.
  - Testes: `tests/unit/test_daily_studio_service.py` e o teste de publicação que confere o resultado.

## Lote 3 — Medição

- [ ] **T12** `[RF-12]` (F3c e F3d fundidos; depois das faixas D e E)
  - Novo `src/application/services/learning/age_metrics.py`: seleção dos vídeos públicos com janela fechada (publicação + idade + 3 dias) e sem observação; coleta por idade 2, 7 e 28 dias gravando nos seis arquivos pelos meios de `ledger_store.py`; placar (função pura sobre os arquivos): inscritos ganhos e perdidos, horas e views da última semana fechada e da anterior, mediana por formato e idade, cinco melhores por views de 7 dias e a lista do que falta.
  - `src/infrastructure/youtube/youtube_analytics_client.py`: reaproveitar `get_video_metrics`; acrescentar totais do canal por período se faltar.
  - `daily_commands.py`: `parse_order("medir o canal")` e despacho somente leitura; falha do Analytics vira status parcial, nunca exceção.
  - Testes: `tests/unit/test_age_metrics.py` (clientes falsos, arquivos em `tmp_path`) e `tests/unit/test_daily_commands.py`.


## Acréscimos de 2026-12-06 (ordem do dono: "faça tudo o que for possível")

- [x] **T17** Vídeo de até 30 min: `GAMEPLAY_MAX` 2100 s; gate de publicação com o mesmo teto (compilação `compilacao-*` com `moment_source == "gigante"` até 4500 s); `--alvo-min` de 20 a 75 (padrão 60) com mínimo de conteúdo bom escalonado (0,75 do alvo); seleção automática de gameplay continua em 1200 a 1500 s (`AUTO_GAMEPLAY_MAX`).
- [x] **T18** Ordens `preparar o canal` (só leitura) e `aplicar o canal` (escrita) para palavras-chave, descrição e idioma padrão: `config/knowledge/channel_profile.yaml`, `daily_channel.py`, verbo `channel_branding` no `OrderLedger`, `update_channel_branding` no `PublicationGateway` com snapshot, readback paciente e desfazer. Revisada duas vezes (achados R1 a R4 corrigidos, exceto R4, aceito).
- **Primeira escrita real (2026-12-06):** a primeira tentativa foi desfeita pelo próprio gateway porque a API devolve `pt` para `pt-BR`; o canal voltou ao estado original (a leitura de confirmação demorou minutos para refletir). Correções: idioma do perfil passou a `pt`; o readback agora distingue `match`, `unchanged` (leitura ainda mostra o estado anterior: recibo `pending`, sem desfazer) e `diverged` (desfaz). A segunda tentativa saiu `VERIFIED` e foi conferida pela API: palavras-chave, descrição e idioma iguais ao perfil, título e imagem preservados.

## Lotes sem código

Diferenças para o `plan-aprovado.md`, que este arquivo substitui: a playlist do vídeo da semana ficou fora da T11 (o dono adiciona no Studio); a fila de 9 vídeos longos agendados até 2026-12-10 fica como está e não é tarefa; a numeração T13 a T16 abaixo é a que vale.

- [ ] **T13** `canal.md`: palavras-chave (até 500 caracteres) e descrição (até 1.000) para o dono colar no Studio; conferência por leitura na API.
- [ ] **T14** Atualizar `origins.md` e `README.md` (política do pós-live, `--abertura`, `medir o canal`).
- [ ] **T15** Primeiro vídeo da semana (quarta 2026-12-09, 18h, com as lives de 06, 07 e 08/12) pelo [quickstart.md](quickstart.md).
- [ ] **T16** Coleta paga do vidIQ depois de 2026-12-13 20:28, por ordem do dono, teto de 120 créditos.
