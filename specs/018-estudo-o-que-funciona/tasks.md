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
