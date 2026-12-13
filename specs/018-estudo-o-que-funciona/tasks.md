# Tarefas — spec 018

Regras para os executores:
- Python 3.14, `.venv`.
- Testes com `.venv/bin/python -m pytest <arquivo> -q -o addopts= -p no:warnings`.
- `ruff check` e `ruff format` só nos arquivos da tarefa.
- Nada de rede, crédito ou geração de imagem nos testes.
- Não toque em arquivos fora da tarefa.
- Sem commit.

## Lote 1 (paralelo)

- [x] **T1 [P] Coletor de outliers por canal** — novo `src/application/services/channel_outliers.py` + `tests/unit/test_channel_outliers.py`.
  - `fetch_channels(service, ids)`: `channels.list(part="snippet,statistics,contentDetails")`, em lotes de 50.
  - `fetch_recent_videos(service, uploads_playlist_id, limit=50)`: `playlistItems.list` mais `videos.list(part="snippet,statistics,contentDetails,liveStreamingDetails")`.
  - Formato do vídeo: `live` quando tem `liveStreamingDetails.actualStartTime`, `short` quando dura ≤ 180 s, senão `long`.
  - `outlier_scores(videos, now)`:
    - por canal e formato, considera só vídeos com 3 dias de idade ou mais;
    - mediana das views; `ratio = views / mediana`, ou `None` se a mediana for 0 ou a amostra tiver menos de 5 vídeos;
    - `outlier = ratio >= 2`.
  - `discover_channels(service, queries)`: opcional, `search.list(type="video", order="viewCount", maxResults=50)` por consulta; devolve os ids de canal únicos.
  - O `service` é injetado: um objeto com `.channels().list(**kw).execute()` e equivalentes, chamado via `asyncio.to_thread`.
  - Testes com um service falso.
- [x] **T2 [P] Cliente da YouTube Reporting API (CTR)** — novo `src/infrastructure/youtube/youtube_reporting_client.py` + `src/application/services/learning/reach.py` + `tests/unit/test_reach.py`.
  - Cliente: `build("youtubereporting","v1", credentials=...)`.
  - `ensure_job(report_type="channel_reach_basic_a1")`: lista os jobs (`jobs().list`) e cria (`jobs().create`) só se não existir; devolve o id.
  - `list_reports(job_id, created_after=None)`.
  - `download(report)`: baixa o CSV pela `downloadUrl` com as credenciais (`google.auth.transport.requests.AuthorizedSession`), em thread.
  - Um `HttpError` 403 com "accessNotConfigured" ou "has not been used" levanta `ReportingApiDisabled` com a URL de ativação tirada da mensagem.
  - `reach.py`:
    - `parse_reach_csv(text)` → linhas `{date, video_id, impressions, ctr}`, com números ou `None`, nunca 0 inventado;
    - `record_reach(rows, base_dir)` grava no ledger **`channel_performance`** (o contrato manda exatamente seis ledgers; não crie outro), pelo `ledger_store.record_observation`, chave `"reach:<video_id>:impressions"` / `"reach:<video_id>:ctr"`, `dimensions={"date": ...}`, `source="youtube_reporting_reach"`, `evidence_id` único por vídeo, data e métrica (idempotente);
    - `ctr_by_video(base_dir, start, end)` → `{video_id: {impressions, ctr_ponderado}}`.
  - Testes com CSV de exemplo, cliente falso e o caso de API desativada.
- [x] **T3 [P] Universo por jogo nas capas + cena do título** — `src/application/services/daily_epic_prompt.py`, `config/knowledge/thumbnail_universe.yaml` e `tests/unit/test_daily_epic_prompt.py`.
  - `thumbnail_universe.yaml` ganha `universos: { arma_reforger: <referência ao bloco atual>, gran_turismo_7: {...} }`.
  - Universo do GT7: carro de corrida em pista, piloto de macacão e capacete, chuva ou noite, faróis, velocidade, marca "PS5 | GRAN TURISMO 7".
    - Proibido: soldado, arma, GPNVG-18, militar, explosão.
  - `build_epic_prompt(..., game=...)`: escolhe o universo pelo jogo (comparação sem acento e sem caixa, com aliases do `series_templates.yaml`). Jogo desconhecido → universo neutro de gameplay, **sem** soldado nem GPNVG-18. Só o Arma Reforger mantém o soldado, o GPNVG-18 e a marca ARMA REFORGER.
  - `scene_from_title(title, game)`: mapeia palavras do título para a cena antes do banco genérico. Exemplos: Arma — "amazônia/selva" → selva; "texas" → fronteira; "helicóptero" → heli; "tanque/blindado" → blindado; "noite/visão noturna" → noite; "sniper/mira" → atirador. GT7 — "chuva" → pista molhada; "nürburgring/nordschleife" → Nordschleife; "drift" → drift; "endurance/24h" → endurance noturno. Sem palavra conhecida → `None`.
  - Testes: GT7 sem as palavras soldado/GPNVG/arma; Arma igual ao de hoje; jogo desconhecido neutro; cena tirada do título.

## Lote 2 (depois do T3; em sequência)

- [x] **T4 Ligar a trava de jogo nos chamadores** — `src/interfaces/cli/daily_commands.py` (`_auto_art`, `_optimize_art`), `src/application/services/daily_cover_flow.py` (`_prepare_one`) e os testes correspondentes.
  - Passam `game` e `scene_from_title` ao `build_epic_prompt`.
  - Referências do GPNVG-18 (`nvg_reference_images`) só no Arma Reforger.
- [x] **T5 Ordem `desfazer capa <vídeo>`** — `src/interfaces/cli/improvement_commands.py`, `daily_commands.py` (`parse_order` + despacho) e `tests/unit/test_improvement_commands.py`.
  - Monta o pacote de restauração a partir de `storage/cover_packages/<id>/previous-cover.jpg` (via `daily_cover_flow._finish_package`, `style_version: "restauracao"`).
  - Aplica só esse pacote pelo `DailyPublication.register_cover/apply_cover`, sem abrir experimento.
  - Só roda com a frase do dono.
- [x] **T6 vidIQ cobrado por tool** — `src/application/services/market_study.py` (`_run_vidiq`) e `src/interfaces/cli/improvement_commands.py` (`market_study`).
  - Usa `CreditBudgetGuard(persistent_ledger=CreditLedger())`.
  - Grava o custo de cada tool; o saldo zero ou a falta de `VIDIQ_CREDITS=1` dão `SEM_CREDITO_OU_DESLIGADO` sem erro.
- [x] **T7 Ordem `medir alcance`** — `daily_commands.py` (`parse_order` + despacho) + `improvement_commands.py`, usando o T2. Só leitura do canal; cria o job uma vez.
- [x] **T8 Pesquisa multi-jogo** — `improvement_commands.market_study` roda para cada jogo do perfil (`config/channel.yaml` / `series_templates`: Arma Reforger e Gran Turismo 7) e usa o T1 sobre `storage/market/channels.json`.

## Lote 3 (orquestrador)

- [x] **T9 Coleta real**: lista de canais, outliers, alcance e vidIQ grátis.
- [x] **T10 Análise e `estudo.md`**: títulos, tags, horários, capas (perfil + leitura visual) e o nosso canal.
- [x] **T11 Universo do GT7 ajustado pelo estudo + prévias** (uma capa de GT7 e uma de Arma, sem aplicar).
- [x] **T12 Docs** (origins/AGENTS/README e as skills `mercado-que-funciona`/`capas-que-funcionam`), handoff e suíte completa.

## Lote 4 — teste do estilo do estudo (decisão do dono, 2026-12-11: "Testar estilo do estudo")

- [x] **T13 Estilo `estudo_018` nas capas de Arma** — `config/knowledge/thumbnail_universe.yaml`, `src/application/services/daily_epic_prompt.py` + testes.
  - Bloco `estilos.estudo_018` no YAML; `build_epic_prompt(..., style="estudo_018")`.
  - Sem `style`: o prompt atual, aprovado, exatamente como hoje.
  - Regras do estilo:
    - cena **de dia**, clara, luz natural, céu visível, cores naturais;
    - **um** soldado em destaque, num papel claro tirado do título (sniper deitado com luneta, piloto ao lado do helicóptero, operador de blindado, soldado na selva);
    - no máximo 2 figuras ao fundo, sem multidão nem explosões em toda parte;
    - **letreiro de 1 a 3 palavras**, grande, branco com contorno escuro, no topo (largura total ou metade);
    - um detalhe de história opcional, como uma distância "600M" ou a bandeira do Brasil no ombro;
    - logo pequeno "PS5 | ARMA REFORGER" num canto;
    - **sem** selo (CORTE / AO VIVO / GAMEPLAY), **sem** barra de marca e **sem** o nome do canal;
    - imagem com brilho alto e contraste forte (nada de pôr do sol escuro).
  - O GPNVG-18 continua travado pelas regras do bloco `nvg`: de dia, **rebatido para cima** no capacete, igual à ficha; o papel de sniper pode ficar sem o óculos visível.
- [x] **T14 Letreiro curto e cena pelo papel** — `daily_epic_prompt.py` / `daily_cover_flow.py` + testes.
  - `short_headline(title, game) -> str | None`, de 1 a 3 palavras, em maiúsculas. Prioridade:
    1. papel (SNIPER, PILOTO, BLINDADO...);
    2. lugar (AMAZÔNIA, TEXAS, FRONTEIRA, KOLGUYEV...);
    3. pergunta curta do título;
    4. senão, as 2 palavras mais fortes do primeiro trecho, sem o jogo e sem a plataforma.
    - Usado no estilo `estudo_018` e no GT7 (limite de 3 palavras).
  - `scene_from_title`: o papel (sniper, luneta, piloto, heli, blindado) vence o lugar, e o lugar vence a hora (noite).
  - O clima acompanha a cena: cena de noite → `noite`; no estilo `estudo_018` → sempre de dia.
- [x] **T15 `preparar capas --videos <ids> --estilo estudo_018`** — `daily_cover_flow.prepare_covers`, `improvement_commands.cover_prepare`, `daily_commands` (opções) + testes.
  - `--videos` prepara só os ids listados, mesmo que a capa já esteja no padrão; os filtros de jogo e de Short continuam valendo.
  - `--estilo` repassa o `style`.
  - O pacote grava `style_version: "estudo_018"`, e o experimento abre com `pattern_id "cover:estudo_018"`.

## Lote 5: estilo do estudo na preparação das lives (ordem do dono, 2026-12-11: "Já montar isso para as preparações das lives")

- [x] **T16 `thumbnail.estilo` no perfil e na live**: `src/application/services/channel_profile.py`, `src/interfaces/cli/daily_commands.py` (só `_auto_art`, o caminho do prompt para colar de `preparar a live` e o default de `--estilo` em `preparar capas` / `_optimize_art`), `src/application/services/daily_cover_flow.py` (default do estilo) + testes.
  - `ChannelProfile.thumbnail_style: str | None`, lido de `thumbnail.estilo` no YAML. Ausente → `None`, que é o estilo aprovado, igual a hoje.
  - Com `estudo_018` e jogo Arma Reforger:
    - `_auto_art` monta a cópia com `short_headline` (título da live, depois o cenário/mapa, depois o hook), `linha1` vazia, clima de dia, e chama `build_epic_prompt(..., kind="live", style="estudo_018")`;
    - o prompt para colar (modo `prompt_epico`) usa o mesmo estilo;
    - `preparar capas` e `_optimize_art` usam o estilo do perfil quando `--estilo` não vier.
  - Jogo que não é Arma (GT7) ignora o estilo e usa o próprio universo.
  - O pacote ou atestado da live grava `style_version: "estudo_018"`.
  - Testes:
    - perfil sem a chave = prompt igual ao de hoje;
    - perfil com `estudo_018` = prompt sem selo e com letreiro curto;
    - GT7 com `estudo_018` = universo GT7.

## Lote 6: erros da preparação da live (ordem do dono, 2026-12-11: "achem as soluções para continuar a executar as funções e os comandos")

- [x] **T17 [P] Provedores de texto por CLI (sem chave)**: novo `src/infrastructure/ai/cli_text_providers.py` + `tests/unit/test_cli_text_providers.py`; `src/infrastructure/ai/registry.py`; `tests/conftest.py`; `.env.example`.
  - `ClaudeCliTextProvider` (name `claude-cli`): roda `claude -p --output-format json` com o prompt por stdin, sem ferramentas, com timeout; lê o campo `result` do JSON.
  - `CodexCliTextProvider` (name `codex-cli`): `codex exec --skip-git-repo-check --ephemeral -s read-only -C <pasta temporária> -o <arquivo> <prompt>`; lê o arquivo de saída.
  - Os dois seguem o port `LLMProvider` (`src/application/ports/providers.py:7-19`): `async generate(prompt, *, metadata=None) -> {"text", "json", "provider", "model", "usage"}`. Com `metadata["json_schema"]`, extrai o JSON do primeiro `{` ao último `}`. Erro, timeout ou saída vazia levantam exceção (o `FallbackLLM` passa ao próximo). `metadata["system"]` vai como prefixo do prompt.
  - `is_available()` = `shutil.which(binário)`; binário pela env `CLAUDE_CLI_BIN` / `CODEX_CLI_BIN`.
  - `registry.py`: conjunto de providers de texto sem chave (como o de imagem, `registry.py:64,124-132`), `text_providers()` inclui `claude-cli` e `codex-cli` sem exigir segredo quando `is_available()`; `describe()` os lista. Ordem padrão `claude-cli,codex-cli,anthropic,gemini,openai`.
  - `tests/conftest.py`: `os.environ["CLAUDE_CLI_BIN"] = "claude-disabled-in-tests"`.
  - Testes com subprocesso falso: sucesso, JSON, erro, timeout e saída vazia; registry (entra sem chave; fora do ar não entra); nenhum teste chama a CLI real.
- [x] **T18 [P] Primeira linha da descrição da live**: `src/application/services/daily_editorial.py` (`build_editorial_description`), `src/application/services/daily_research.py` (linha ~1016 e a chamada ~1079), `src/interfaces/cli/daily_commands.py` (SÓ a opção `--primeira-linha` e o repasse ao contexto) + testes.
  - Com `--primeira-linha "<texto>"`: essa frase exata.
  - Senão, com título do dono (`--title`): "<título sem o sufixo " | …">. Ao vivo no <plataforma>!".
  - Senão, com cenário: "<cenário>, ao vivo no <plataforma>!".
  - Senão, a frase de hoje, sem mudança.
  - Testes: as 4 regras, e o caminho A (editorial) e o B (template).
  - `daily_commands.py` tem mudanças de OUTRA sessão (`--agora`, `--republicar`, `now_flag`, `republish`, `execute_social`): não tocar.
- [x] **T19 Ordem `diagnosticar ia`** (depois de T17 e T18): `improvement_commands.py`, `daily_commands.py` (só `parse_order` e o despacho) + testes. Só leitura.
  - Para cada provider de texto: manda "Responda apenas OK." e devolve `OK`, `FALHOU` ou `SEM_CHAVE`, com o motivo curto (nunca o valor de chave).
  - Para imagem: só `is_available()`, sem gerar.
  - Ponto injetável para os testes; nada de rede nos testes.
- [x] **T20 Tarefa `canal-saude` no Hermes**: orquestrador.
- [x] **T21 Refazer a preparação da live** e conferir: orquestrador.

## Lote 7: o que ficou aberto, medição de 14 dias e textos naturais (plano aprovado em 2026-12-11, Adendo 8)

- [x] **T22 [P] Cadeia sem OpenAI, checagem de formato de chave e aviso do ChatGPT Plus**: `src/infrastructure/ai/registry.py`, `.env.example`, `src/interfaces/cli/improvement_commands.py` (SÓ `ai_diagnose` e helpers novos), `src/interfaces/cli/secrets_commands.py` + testes (`tests/unit/test_provider_registry.py`, `tests/unit/test_improvement_commands.py`, `tests/unit/test_secrets_commands.py` se existir, senão crie).
  - `registry.py`: a ordem padrão de TEXTO passa a `claude-cli,codex-cli,gemini` e a de IMAGEM a `codex,gemini`. `openai` continua disponível quando listada de propósito nas variáveis.
  - `.env.example`: as duas linhas novas, e um comentário com `CODEX_PLAN_ENDS=` (data AAAA-MM-DD do fim do ChatGPT Plus). O `.env` local já foi ajustado pelo orquestrador.
  - `ai_diagnose`: nova chave `chaves` no retorno e em `storage/improvement/health/AAAA-MM-DD-ia.json`. Para `anthropic_api_key` (começa com `sk-ant-` e tem 80+ caracteres), `openai_api_key` (começa com `sk-` e tem 40+) e `gemini_api_key` (35+): `OK`, `CHAVE_TRUNCADA` (mostra só o tamanho e o prefixo de 6 caracteres, nunca o valor) ou `SEM_CHAVE`. Não chama API.
  - `ai_diagnose`: nova chave `plano_codex` quando a env `CODEX_PLAN_ENDS` existir: `{"vence_em_dias": N, "aviso": "..."}`; aviso a partir de 3 dias antes ("o ChatGPT Plus vence em N dias; depois disso o Codex para: texto cai para claude-cli e gemini, capas voltam para a caixa do Gemini"); depois da data, `VENCIDO`. Data inválida = ignorada. O `resumo` cita `CHAVE_TRUNCADA` e o aviso quando houver. Para os testes, a data de hoje é injetável.
  - `secrets_set`: se o valor for curto demais para o nome (anthropic_api_key < 80, openai_api_key < 40, gemini_api_key < 35), avisa em stderr ("parece cortado: N caracteres") e pede confirmação (`click.confirm`); com `--from-stdin`, recusa (exit 1) a menos que venha `--force`. Nunca imprime o valor.
- [x] **T23 [P] Janela de 14 dias, amostra mínima e relatório por estilo**: `src/application/services/learning/experiments.py`, `src/application/services/learning/experiment_loop.py`, `scripts/hermes_estudo_semanal_dados.py` + testes (`tests/unit/test_learning_experiments.py`, `tests/unit/test_experiment_loop.py`).
  - `VALID_WINDOWS` ganha o 14.
  - `close_due`: para o padrão `cover:estudo_018`, o experimento só vence com 14 dias, e a janela do "depois" é de 14 dias. Para comparar com a base de 7 dias, normalizar para o mesmo número de dias (dividir o "depois" de 14 dias por 2). Vale também para os 3 já abertos, que têm `window_days=7` gravado: use um mapa `PATTERN_MIN_DAYS = {"cover:estudo_018": 14}` aplicado na hora de fechar. Os outros padrões não mudam.
  - **Amostra mínima:** se base + depois do vídeo somarem menos de 50 views, não promove nem desfaz: o experimento continua aberto (vai numa lista nova `aguardando` do retorno) até completar 28 dias desde a troca; passados os 28 dias, fecha com o veredito `sem_amostra`, que nunca é elegível a padrão e nunca entra em `rollback`.
  - `scripts/hermes_estudo_semanal_dados.py`: nova seção "Estilos (soma por padrão)": por `pattern_id`, quantos experimentos abertos e fechados, soma das views da base, soma do "depois" dos fechados e a data prevista do veredito (aplicação + 14 dias para `cover:estudo_018`, + 7 para os outros). Texto fixo: "estilo derivado de estudo (hipótese), não provado". Nova seção "Vídeos intocáveis": lê `storage/channel_inventory/hold.json` (`video_ids` e `motivos`) e lista cada vídeo com o motivo.
  - Nada de rede nos testes.
- [x] **T24 [P] Módulo de textos naturais**: novo `src/application/services/natural_text.py` + `tests/unit/test_natural_text.py`. Só esses dois arquivos.
  - `check_natural(text, kind, recent=()) -> list[str]` devolve a lista de problemas (vazia = ok). `kind` em `capa`, `titulo_short`, `legenda_reel`.
    - Sempre: rejeita "observad[oa] no jogo"; rejeita rótulo de evento: primeira palavra em {explosão, explosões, combate, tiro, tiros, morte, avanço, resgate, rajada, rajadas}, segunda em {no, na, nos, nas, do, da, perto, em, de} e sem `?`, `!`, `…`, nem primeira pessoa (eu, meu, minha, nosso, nossa, a gente, nós); no máximo 1 emoji; repetição: mesma abertura de 2 palavras que alguma das 8 mais recentes em `recent`, ou mesma palavra-evento das 3 mais recentes.
    - `capa`: até 6 palavras, sem emoji, sem hashtag, sem ponto final duplo.
    - `titulo_short`: até 100 caracteres sem contar as hashtags, até 14 palavras, não pode estar todo em maiúsculas.
    - `legenda_reel`: até 2.200 caracteres, até 5 hashtags.
  - `HUMAN_BANK`: dicionário por tipo de evento (COMBAT, EXPLOSION, RESCUE, ADVANCE, DEATH, HUMOR) com 5 frases humanas curtas cada, escritas à mão e que passam em `check_natural` (ex.: "Foi por pouco.", "Isso não estava no plano.", "E agora?", "Quase não deu.", "Segura essa posição!"). Teste garante que todas passam.
  - `async short_variants(llm, *, moment, game, avoid, kind, n=5) -> dict`: `llm` é um objeto com `async generate(prompt, *, metadata=None)` (port `LLMProvider`, `src/application/ports/providers.py`). `moment` = `{"event": "EXPLOSION", "descricao": ..., "transcricao": ..., "cenario": ...}`. Monta o prompt em português com as regras (voz de quem viveu a cena; um detalhe concreto + emoção ou pergunta; nada de rótulo de evento; só o que o trecho mostra, sem inventar; exemplos bons e ruins), pede JSON `{"variantes": ["...", ...]}` com `json_schema`, filtra com `check_natural`. Retorna `{"escolhido": str, "alternativas": [até 2], "fonte": "llm"|"banco", "descartadas": [{"texto":..., "motivos":[...]}]}`. A escolhida é a primeira que passa (preferir a que tem pergunta ou primeira pessoa). Se `llm` for `None`, levantar exceção ou não render nenhuma que passe: usa o `HUMAN_BANK` do evento e `fonte: "banco"`.
  - `reel_caption(...)`: mesma ideia com `kind="legenda_reel"`.
  - Exemplos ruins que os testes precisam recusar: "Explosão no saco de areia", "Tiro no muro", "Combate observado no jogo", "Explosão perto do posto". Bons que precisam passar: "Essa explosão estourou do meu lado!", "Granada resolve?", "Inimigo atravessando a rua a 100 metros… e tinha mais.", "Foi por pouco.".
  - Sem rede e sem IA nos testes (provedor falso).
- [x] **T25 Ligar `natural_text` nos Shorts**: `daily_media.py` (`_metadata`), `daily_seo.py` (`build_media_metadata`), `daily_short_cover.py`: depois da T24. Não editar `social_publication.py` nem `social_commands.py` (outra sessão).
- [x] **T26a [P] Ordem `estudar o vidIQ` (a parte paga, dentro do teto)**: novo `src/application/services/vidiq_study.py` + `tests/unit/test_vidiq_study.py`; `src/interfaces/cli/improvement_commands.py` (função `vidiq_study` e ramo em `run()`); `src/interfaces/cli/daily_commands.py` (SÓ `parse_order` e a lista do despacho); `tests/conftest.py` (desligar o cliente real). Só leitura no canal; gasta créditos do vidIQ.
  - Ordem: "estudar o vidiq" / "estudar o vidIQ" → ação `vidiq_study`. Só roda com `VIDIQ_CREDITS=1` no ambiente; sem isso devolve `SEM_CREDITO_OU_DESLIGADO` sem erro.
  - Todas as ferramentas custam **5 créditos por chamada** (lido no `vidiq-doctor`). Teto da ordem: **300 créditos** no total, e o `CreditLedger` (70/dia, 2.000/mês) manda: se o ledger recusar, para e relata o que já fez. Antes de chamar, `vidiq_balance` (grátis); se o saldo for menor que o custo previsto, faz só o que couber, na ordem de prioridade abaixo.
  - Plano de chamadas (≈ 33 chamadas, ≈ 165 créditos), em ordem de prioridade, cada uma com cache de 24 h (`src/infrastructure/vidiq/research_cache.py`) e cobrada por `CreditBudgetGuard(persistent_ledger=CreditLedger())`:
    1. Capas (≤ 60 créditos): `vidiq_title_thumbnail_wins` com `summary` "arma reforger" e "gran turismo 7" (`changeType` "thumbnail" e "both", `publishedWithin` "3_months"); `vidiq_score_thumbnail` (`videoId`) para 1G5IxQvr4qY, AXZVU7RdySw, Oz2FOZu9dDE, 5eHz6PjGxaA e sg1wxADzIPA (as capas novas do estilo do estudo).
    2. YouTube (≤ 120 créditos): `vidiq_outliers` com `keyword` "arma reforger" e "gran turismo 7" × `contentType` "long" e "short"; `vidiq_trending_videos` (`videoFormat` obrigatório, `titleQuery`) para os mesmos temas, formatos long e short; `vidiq_keyword_research` com `mode` "research" e `keyword` "arma reforger ps5", "gran turismo 7" e "arma reforger brasil".
    3. Reels e Shorts (≤ 120 créditos): `vidiq_instagram_tiktok_outlier_search` com `query` e `audienceQuery` juntos (ex.: query "arma reforger gameplay" e audienceQuery "jogadores de milsim e de tiro tático"; e outra com "gran turismo 7" e "jogadores de corrida no PlayStation"), `datePostedAfter` 90 dias atrás.
  - Saída: `storage/market/vidiq-AAAA-MM-DD.json` com, por chamada: ferramenta, argumentos, status (OK, SEM_CREDITO, ERRO, CACHE), créditos gastos e os destaques tirados da resposta (título, canal, views, razão de outlier ou nota, quando houver; nunca a resposta inteira bruta de um único campo gigante: corte em 40 itens por chamada). Retorno da ordem: `{"status", "creditos_gastos", "saldo_antes", "saldo_depois", "chamadas": [resumo], "arquivo"}`.
  - Para chamar o vidIQ, siga o padrão que já existe em `improvement_commands.vidiq_tools` (`build_vidiq_client()` como contexto assíncrono e `call_tool(nome, argumentos)`), com um ponto injetável `VIDIQ_STUDY_CLIENT_FACTORY` desligado em `tests/conftest.py` (levanta).
  - Testes com cliente falso: respeita o teto de 300 e o ledger, para quando falta crédito, usa cache, mascara erro, grava o arquivo, `SEM_CREDITO_OU_DESLIGADO` sem `VIDIQ_CREDITS=1`. NUNCA chamar o vidIQ de verdade.
  - `daily_commands.py` tem trechos de outra sessão (`--agora`, `--republicar`, `execute_social`): não tocar.
- [x] **T26b [P] Estudo de canais também para Shorts**: `scripts/estudo_canais.py` + teste novo `tests/unit/test_estudo_canais_shorts.py` (função pura). Folhas de contato dos Shorts que mais crescem (grupos `arma_int`, `arma_br`, `gt7_int`; formato `short`), quadros de `hqdefault` como já faz para os longos; análise do título de Short por grupo já existe (`analyze_titles`), acrescentar no resumo impresso os 8 títulos de Short com maior razão por grupo e a classificação de cada um por padrão simples: pergunta, "X vs Y", número, superlativo ("most", "mais", "deadliest"), frase em 1ª pessoa, rótulo de evento. Sem rede nos testes: separe a classificação numa função pura e teste só ela.
- [x] **T27 Skill `texto-natural`** (Hermes cria, o orquestrador revisa e espelha) e memória: orquestrador.
- [x] **T28 Ordem `variar texto` (variações de título de Short, legenda de Reel e letreiro de capa)**: `src/interfaces/cli/improvement_commands.py` (função `text_variants` e ramo em `run()`), `src/interfaces/cli/daily_commands.py` (`parse_order`, o despacho e as opções novas do comando) + testes (`tests/unit/test_improvement_commands.py`, só no fim); `tests/conftest.py` (uma linha). Só leitura: não escreve no YouTube nem no Instagram.
  - Uso: `daily 'variar texto' --evento COMBAT|EXPLOSION|RESCUE|ADVANCE|DEATH|HUMOR --tipo titulo_short|capa|legenda_reel --descricao "<o que o trecho mostra>" [--cenario "<cenário>"]`. `--evento` e `--descricao` são obrigatórios; `--tipo` padrão `titulo_short`. Confira se esses nomes já existem no comando antes de criar (se houver conflito, use `--tipo-texto`).
  - Faz: monta `avoid` com os 8 títulos de Short mais recentes de `storage/channel_inventory/videos.json` (formato `short`, do mais novo para o mais antigo, sem as hashtags); obtém o texto de IA por `ProviderRegistry(get_secret_provider()).primary_text()` (o mesmo que `_auto_art` usa; ponto injetável `TEXT_VARIANTS_LLM_FACTORY`, que o conftest desliga); chama `natural_text.short_variants(llm, moment={"event":..., "descricao":..., "transcricao": "", "cenario":...}, game=<jogo do perfil>, avoid=..., kind=...)` ou `natural_text.reel_caption(...)` para `legenda_reel`.
  - Saída em JSON: `{"status": "OK"|"BANCO", "tipo", "escolhido", "alternativas", "fonte", "descartadas"}`; `BANCO` quando a IA não estava disponível e a frase veio do banco de reserva. Nunca grava nada.
  - Testes com IA falsa: variações aceitas, variações recusadas pelo `check_natural` (ex.: "Explosão no saco de areia"), sem IA vira banco, `avoid` usa os Shorts recentes, a ordem é reconhecida pelo `parse_order` e não aparece em nenhuma lista de ordens que escrevem.
  - `daily_commands.py` tem trechos de outra sessão (`--agora`, `--republicar`, `execute_social`): não tocar.

## Lote 8: correções da auditoria do canal (ordem do dono, 2026-12-11: "Pode corrigir")

- [x] **T29 [P] Barrar texto de detector e criar o tipo `titulo_longo`**: `src/application/services/natural_text.py`, `src/application/services/daily_optimize.py` (SÓ `_best_moment`, `validate_metadata` e as constantes de marcadores) + testes (`tests/unit/test_natural_text.py`, `tests/unit/test_daily_optimize.py`, só testes novos no fim).
  - Causa: `_best_moment` usa `key_moments[0].description` como `factual_summary`, e o detector local (`src/infrastructure/ai/local_visual_provider.py:61`) escreve "High visual activity frame from local asset (contrast=79.2, sharpness=5792.8)". Isso virou o título de um vídeo longo.
  - `natural_text.is_detector_text(text) -> bool`: verdadeiro para textos técnicos do detector ("High visual activity", "from local asset", "contrast=", "sharpness=", "LOCAL_ASSET", "frame from") e para os rótulos fixos do classificador ("… observado/observada no jogo", "Deslocamento sem combate", "Corte: aguardando revisão editorial"). `check_natural` passa a recusar com o problema "texto técnico do detector".
  - `daily_optimize._best_moment`: descrição que `is_detector_text` NÃO conta como resumo (`factual_summary` fica vazio e a fala continua valendo como evidência).
  - `daily_optimize.validate_metadata`: levanta `OptimizeError` se o título ou a descrição contiver texto de detector.
  - Novo `kind` `titulo_longo` em `check_natural` e em `short_variants`: até 100 caracteres, de preferência até 70; sem hashtags; sem emoji; sem duração em minutos ("24 min", "25 minutos"); não pode estar todo em maiúsculas; sem rótulo de evento; sem texto de detector. O pedido à IA para esse tipo escreve títulos de vídeo longo no molde que o estudo mostrou: papel + risco + lugar, em primeira pessoa ou com pergunta, usando só fatos do texto fornecido.
  - Os testes antigos continuam passando sem mudar expectativas.
- [x] **T30 `--so-titulo` e limite de tempo na otimização** (depois da T29): `src/application/services/daily_optimize.py` (nova `prepare_title_only`), `src/interfaces/cli/daily_commands.py` (só `_optimize_prepare`, a opção `--so-titulo`, o `--title` já existente e o tipo `titulo_longo` em `--tipo` de `variar texto`) + testes.
- [x] **T32 [P] Letreiro natural das capas** : `src/application/services/daily_cover_flow.py`, `src/interfaces/cli/improvement_commands.py` (SÓ `cover_prepare`), `config/knowledge/letreiros_por_video.yaml` (novo) + testes (`tests/unit/test_daily_cover_flow.py`, `tests/unit/test_improvement_commands.py`, só testes novos no fim).
  - Problema: no estilo `estudo_018` o letreiro de reserva de `short_headline` pega "as duas palavras mais longas do título" e sai estranho ("VERDADE SERVIDOR", "REALISTA SERVIDOR"). 
  - Novo arquivo `config/knowledge/letreiros_por_video.yaml` com `letreiros: {<video_id>: "TEXTO"}`, escolhido pelo dono (vence tudo). Preencha: IIlNAPaNtqA: "MILSIM DE VERDADE"; THgi8Bw-tHI: "MILSIM NO CONSOLE"; FJLg3XSqW9Y: "REALISMO COM MODS"; BSbaTt_8j3Y: "SOB ATAQUE NO TORREÃO". Cada letreiro deve passar em `check_natural(..., "capa")` (teste).
  - Ordem de escolha do letreiro no estilo `estudo_018`: 1) o arquivo acima; 2) `short_headline` por papel, lugar e fato (tabelas); 3) IA: `natural_text.short_variants(llm, kind="capa", moment={"event": "COMBAT", "descricao": <título do vídeo>, ...})`; 4) banco de frases neutras. **Nunca** "as duas palavras mais longas" (remover esse último recurso do estilo do estudo; no estilo antigo continua como está).
  - `prepare_covers` e `_prepare_one` ganham o parâmetro opcional `text_llm` (objeto com `async generate(prompt, *, metadata=None)`); `cover_prepare` o monta pelo mesmo ponto injetável que `text_variants` usa (`TEXT_VARIANTS_LLM_FACTORY`); se falhar, segue sem IA.

## Lote 9: texto de cada Short preparado (ordem do dono, 2026-12-12: "Criar comando")

Problema: `--titulo-short` vale um título só para todos os `--trecho` do dono, e preparar de novo apaga os candidatos ainda não publicados. A live de 2026-12-11 tem 2 Shorts preparados (achados pelo leitor Qwen) com título do banco genérico e a descrição começando pelo rótulo do detector ("Combate observado no jogo"). O dono precisa gravar um texto próprio em cada Short, sem preparar de novo.

- [x] **T33 `ajustar texto do short`**: novo método `set_candidate_text` em `src/application/services/daily_workflow.py` (só ele), roteamento e opções em `src/interfaces/cli/daily_commands.py` (SÓ o necessário), testes novos no fim de `tests/unit/test_daily_workflow.py` (ou no arquivo que já testa `set_owner_short_title`; ache com grep) e de `tests/unit/test_daily_commands.py`.
  - Frase: `daily 'ajustar texto do short <candidate_id>' --titulo-short "<gancho>" --descricao "<texto>" [--session-id S]`. Roteie no `parse_order` como `desfazer capa` (regex em texto normalizado, id do candidato = último termo do texto original, 20 caracteres hexadecimais; erro claro em português se faltar). Ação nova `short_text`.
  - `DailyWorkflow.set_candidate_text(session_id, candidate_id, *, title_hook, description)`:
    - carrega a sessão com o `store.lock`; candidato precisa existir em `state["candidates"]`, ser `kind == "shorts"` e NÃO ter `order_id` (já autorizado/publicado): senão `DailySessionError` em português.
    - valida o gancho com `natural_text.check_natural(title_hook, "titulo_short")` (sem as hashtags): qualquer problema vira `DailySessionError` com a lista.
    - valida a descrição: não vazia, até 5.000 bytes em UTF-8, sem texto de detector (`natural_text.is_detector_text`), sem os rótulos do classificador.
    - título final = gancho + as hashtags que o título atual do candidato já tem (`#\w+` no fim, na mesma ordem; se não tiver nenhuma, use `#armareforger #gaming #milsim #ps5`) e no máximo 100 caracteres; se passar, `DailySessionError`.
    - grava `title`, `description` e recalcula `title_niche_check` com `daily_title.niche_title_check(title, game=state["context"]["game"], kind="shorts")`; acrescenta `candidate["text_source"] = "dono"`. Não mexe em mídia, hashes, tags, `video_path` nem `qc`. Se existir `report.packaging_review`, remova só essa chave (ficou velha; a revisão de empacotamento se refaz ao preparar) — confira com grep se algo exige a chave antes de publicar e, se exigir, chame `review_packaging` do mesmo jeito que `daily_workflow` faz na preparação.
    - salva com `store.save` e devolve `{"session_id", "candidate_id", "title", "description", "text_source"}`. Nenhum efeito remoto.
  - CLI: `--descricao` (já existe? veja; se existir com outro uso, reutilize o mesmo parâmetro `description` só nesta ação e valide), `--titulo-short` já existe e hoje exige `--trecho`: relaxe essa regra só quando a ação for `short_text` (nas outras ações o erro atual continua). Em `short_text`, `--titulo-short` e `--descricao` são obrigatórios (erro em português). A saída imprime o resultado do método, em JSON, como as outras ordens locais.
  - Testes (sem rede, sem IA): ajusta título e descrição de um candidato e mantém as hashtags; recusa candidato inexistente, candidato já com `order_id`, gancho com texto de detector/rótulo, descrição com "Combate observado no jogo", título final com mais de 100 caracteres; `--titulo-short` sem `--trecho` continua recusado nas outras ordens; `parse_order('ajustar texto do short 149cec22b54b23b0e3c8')` devolve a ação nova.
  - Restrições: `daily_commands.py` tem mudanças não commitadas de OUTRA sessão (`--agora`, `--republicar`, `now_flag`, `republish`, `execute_social`): não toque nelas. Não toque em `social_*`. Sem commit.
  - Verificação: `.venv/bin/python -m pytest tests/unit/test_daily_workflow.py tests/unit/test_daily_commands.py tests/unit/test_natural_text.py -q -o addopts= -p no:warnings` verde (ajuste os nomes de arquivo ao que existir); `ruff check` sem erro novo nos .py alterados.

## Lote 10: comandos `iniciar` e `finalizar` (desenho aprovado pelo dono, 2026-12-12: "Aprovo")

Contexto: `iniciar` = o mesmo que `live ativa`, mas confere antes tudo o que já atrapalhou (e para sem escrever se algo bloquear); `finalizar` = o mesmo que `live finalizada`, mas escolhe a sessão certa sozinho e devolve um resumo para o dono. As frases antigas continuam. As travas são as de sempre: só rodam com a frase na mensagem atual do dono; nada ganha permissão nova (visibilidade, exclusão, comentários, banner e trailer continuam fora). Causa-raiz do engano de 2026-12-12: `DailySessionStore.select(purpose="finish")` só considera sessões sem `ended_at`; depois de uma finalização que falhou de forma recuperável a sessão certa tem `ended_at` e some da escolha, e uma sessão antiga ainda "ativa" (`2026-12-05-3`) é escolhida.

- [x] **T34 [P] Conferência prévia do `iniciar`**: arquivo NOVO `src/application/services/daily_preflight.py` + `tests/unit/test_daily_preflight.py`. Função pura `start_preflight(state: dict, *, today: date, storage: Path, which=shutil.which, disk_free=None, reader_available=None) -> dict`, onde `disk_free` é um callable `(Path) -> int` (bytes livres; padrão `shutil.disk_usage(p).free`) e `reader_available` é um callable `() -> bool` (padrão: `QwenCpu.from_environment() is not None`, de `src/application/services/daily_game_events.py`, com qualquer exceção virando False). Devolve `{"status": "OK"|"AVISOS"|"BLOQUEADO", "checks": [{"nome": str, "status": "OK"|"AVISO"|"BLOQUEIO", "detalhe": str}]}` (status geral = BLOQUEADO se algum BLOQUEIO, senão AVISOS se algum AVISO, senão OK). Conferências, em português:
  1. `sessao`: BLOQUEIO se `state.get("ended_at")` ("a sessão já foi encerrada").
  2. `idade_da_sessao`: `state["date"]` (AAAA-MM-DD) comparado a `today`; BLOQUEIO se a diferença for maior que 1 dia ("a sessão é de N dias atrás; use --session-id da live de hoje").
  3. `pacote_da_live`: BLOQUEIO se `state.get("live_package")` faltar ou o arquivo não existir.
  4. `capa`: BLOQUEIO se `state.get("art", {}).get("live")` faltar, `valid` for falso ou o arquivo `path` não existir.
  5. `espaco_em_disco`: `disk_free(storage)`: BLOQUEIO abaixo de 6 GB, AVISO abaixo de 15 GB (a finalização baixa a gravação inteira, uns 4 GB), senão OK com o valor em GB.
  6. `leitor_de_cenas`: AVISO se `reader_available()` for falso ("sem o leitor de cenas a live não gera Shorts sozinha; veja a skill saude-do-sistema").
  7. `ia_de_texto`: AVISO se nem `which("claude")` nem `which("codex")` achar programa ("sem IA de texto o texto cai no banco de frases").
  Testes: um por conferência (OK e falha) com `state` falso e `tmp_path`, status geral nos três casos, e que a função não escreve nada (a pasta não muda).
  Verificação: `.venv/bin/python -m pytest tests/unit/test_daily_preflight.py -q -o addopts= -p no:warnings` verde; `ruff check` limpo nos 2 arquivos.
- [x] **T35 [P] Escolha segura da sessão ao finalizar**: `src/application/services/daily_session_store.py` (SÓ `DailySessionStore.select`) + testes novos no fim de `tests/unit/test_daily_session_store.py` (ache o arquivo de testes do store; se não existir, crie `tests/unit/test_daily_session_select.py`). Para `purpose == "finish"`: elegíveis = sessões sem `ended_at` MAIS as recuperáveis (`ended_at` preenchido, `state.get("status") == "FAILED_RECOVERABLE"` e `phase == "LIVE_FINISHED"`); escolher a de maior `created_at`; se a escolhida tiver `created_at` com mais de 3 dias, levantar `DailySessionError("A sessão mais recente aberta é de <N> dias atrás (<id>); informe --session-id da live que acabou.")`. Com `session_id` explícito nada muda. Os outros `purpose` ficam como estão. Testes: recuperável mais nova vence sessão antiga ainda ativa (o caso de 2026-12-05-3 × 2026-12-11-1); sem recuperável escolhe a mais nova sem `ended_at`; sessão de mais de 3 dias levanta erro; `--session-id` explícito vence. Os testes antigos NÃO podem ser alterados: se algum conflitar, pare e relate.
  Verificação: `.venv/bin/python -m pytest tests/unit -q -o addopts= -p no:warnings -k "session"` verde e a suíte `tests/unit/test_daily_commands.py` verde; `ruff check` limpo.
- [x] **T37 [P] Resumo do `finalizar`**: arquivo NOVO `src/application/services/daily_finish_summary.py` + `tests/unit/test_daily_finish_summary.py`. `finish_summary(state: dict, *, reader_available: bool) -> dict` e `render_markdown(summary: dict) -> str`. Use como exemplo real o arquivo `storage/live_sessions/2026-12-11-1/daily.json` (só leitura; copie um trecho mínimo para o teste, sem caminhos pessoais) para ver os campos: `candidates` (cada um com `candidate_id`, `kind`, `title`, `description`, `video_path`, `qc.ffprobe.duration_seconds`, `moment_source`, `order_id`, `result.status`), `formats` ({"shorts": "READY_FOR_REVIEW" ...}), `source_chapters` (`status`, `count`, `text_path`), `finish_result` (`live_id`, `source_status`, `source` com `duration_seconds` e `height`). O resumo (chaves em português): `sessao`, `live_id`, `fonte` (`duracao_min`, `altura`), `formatos`, `shorts` (lista com `id`, `titulo`, `arquivo`, `duracao_s`, `origem`, `texto_do_dono` booleano = `text_source == "dono"`, `agendado` booleano = tem `order_id`), `agendado` (candidatos com `order_id`: `id`, `tipo`, `status`), `capitulos` (`status`, `quantidade`, `arquivo`), `avisos` e `conferir` (listas de frases em português). Regras dos avisos: sem Shorts e `reader_available` falso → "o leitor de cenas não está instalado"; sem Shorts com leitor → "o leitor não achou combate; escolha trechos com --trecho"; Short cuja descrição contém `natural_text.is_detector_text` → "descrição com rótulo do detector; use `ajustar texto do short`"; capítulos que começam por "Fala:" em mais da metade → "capítulos fracos (frases de fala); não aplique como estão"; `source_status` diferente de "DISPONÍVEL" → "a gravação ainda não ficou disponível". `conferir`: sempre inclui "assistir cada Short com áudio antes de publicar" quando houver Shorts não agendados, e "conferir no Studio o vídeo da live e a capa". `render_markdown` devolve um texto curto em português com esses blocos. Sem rede, função pura.
  Verificação: `.venv/bin/python -m pytest tests/unit/test_daily_finish_summary.py -q -o addopts= -p no:warnings` verde; `ruff check` limpo.
- [x] **T36 Ligar `iniciar` e `finalizar` na CLI** (depois de T34, T35 e T37): `src/interfaces/cli/daily_commands.py` (SÓ o necessário) + testes novos no fim de `tests/unit/test_daily_commands.py`.
  - `parse_order`: `iniciar` e `iniciar a live` → `("start", (), {})`; `finalizar` e `finalizar a live` → `("finish", (), {"resumo": True})`. Atenção ao texto normalizado como nas outras frases; `live ativa` e `live finalizada` continuam iguais (os testes antigos não mudam).
  - Opção nova `--so-checar` (flag): só vale com `iniciar` (erro em português nas outras ordens). Com ela roda só a conferência, emite o resultado e termina SEM ativar e SEM escrever no YouTube.
  - `iniciar`: escolhe a sessão com `store.select(session_id, purpose="activate")`, monta o `state` com `store.load`, chama `start_preflight(state, today=<hoje em America/Sao_Paulo>, storage=<pasta storage do projeto>)`. Se o status for `BLOQUEADO`: emite `{"status": "NAO_INICIADA", "session_id": ..., "preflight": ...}` e sai com erro (`click.ClickException` com a lista de bloqueios), sem chamar `workflow.activate`. Senão segue exatamente o ramo de `activate` de hoje e acrescenta `preflight` ao resultado final.
  - `finalizar`: segue o ramo de `finish` de hoje (aceita `--no-publish`, `--so-encerrar`, `--trecho`, `--session-id`, `--live-id`). Quando `updates.get("resumo")` e não for `--so-encerrar`, depois do resultado carrega o `state`, chama `finish_summary(state, reader_available=<mesma checagem do preflight>)`, grava `<pasta da sessão>/resumo.md` (render_markdown) e acrescenta `resumo` (o dicionário) ao resultado. Falha ao montar o resumo NUNCA derruba a finalização: capture a exceção e coloque `resumo_erro` no resultado.
  - Nenhuma permissão nova: `iniciar` e `finalizar` ficam no mesmo conjunto de ordens de escrita que `live ativa` e `live finalizada` em qualquer lista ou checagem do arquivo que enumere essas ações (procure `"activate"` e `"finish"` no arquivo e em `daily_workflow.py`/`daily_session_store.py` e trate `start` como `activate`).
  - ATENÇÃO: `daily_commands.py` tem mudanças não commitadas de OUTRA sessão (`--agora`, `--republicar`, `now_flag`, `republish`, `execute_social(... {"immediate": ...})`). Não toque nelas.
  - Testes (sem rede, cliente falso como nos testes do `daily`): `parse_order` das 4 frases novas; `iniciar --so-checar` não chama `workflow.activate`; preflight bloqueado não ativa e retorna erro; preflight ok ativa; `--so-checar` com outra ordem é recusado; `finalizar` devolve `resumo` e grava `resumo.md`; erro no resumo não derruba a finalização.
  - Verificação: `.venv/bin/python -m pytest tests/unit/test_daily_commands.py tests/unit/test_daily_preflight.py tests/unit/test_daily_finish_summary.py -q -o addopts= -p no:warnings` verde; `ruff check` limpo.
- [x] **T38 Documentos** (depois de T36): `AGENTS.md` e `origins.md` (linhas das ordens: `iniciar` = escreve no YouTube como `live ativa`, com conferência prévia e `--so-checar`; `finalizar` = como `live finalizada`, com resumo em `resumo.md`; a regra "só rode ... quando a pessoa disser essa frase na mensagem atual" passa a listar também `iniciar` e `finalizar`), `.claude/skills/canal-diario/SKILL.md` e `docs/COMECE_AQUI.md` se a rotina estiver descrita lá.
