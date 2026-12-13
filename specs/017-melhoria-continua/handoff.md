# Handoff — Spec 017 (melhoria contínua do canal, N3)

Data: 2026-12-11 · Estado: **lotes 0 a 2 e partes dos lotes 3 a 6 implementados e testados localmente; nada commitado; nenhuma escrita remota feita.**

## Feito
- **Contrato:** spec/plan/research/data-model/tasks/quickstart; `origins.md` (seção "Melhoria contínua", 6 ordens novas), `AGENTS.md`, `README.md`, `docs/AGENTS_NOTES.md`, constituição v1.1, `.specify/memory/roadmap.md`.
- **Capas pelo Codex:** `src/infrastructure/ai/codex_cli_image_provider.py` (`codex exec` + `image_gen`, sem chave), registrado em `registry.py` (padrão `codex,gemini,openai`, sem segredo). `tests/conftest.py` desliga o Codex real nos testes (`CODEX_CLI_BIN`).
- **Estilo único:** `daily_epic_prompt.build_epic_prompt(kind=live|video|short)`; `_optimize_art` (otimizar o vídeo) usa o gerador spec 014 e todos os providers; ledger de capas grava `provider`, `image_sha256`, `style_version`.
- **Auditoria e lote de capas:** `daily_cover_audit.py`, `daily_cover_flow.py` (`list_videos_for_audit`, `run_audit`, `apply_date_rule`, `prepare_covers`, pacotes `kind: "cover"`).
- **Escrita só de capa:** `DailyPublication.register_cover` / `apply_cover` (ordem com a única operação `thumbnail`; readback com nova tentativa após 15 s; não toca metadados nem visibilidade).
- **CLI:** `improvement_commands.py` + 6 ordens em `daily_commands.py` (`auditar as capas`, `preparar capas`, `aplicar capas`, `melhorar o canal [--sombra]`, `autorizar melhoria contínua [--confirmo-limites]`, `pausar melhoria contínua`).
- **Ordem permanente:** `standing_order.py` (escopo, limites, validade 30 dias, sombra 3 dias, descanso 28 dias, 1 título por vídeo, idade mínima 7 dias).
- **Aprendizado (serviços prontos, ainda não ligados à geração):** `learned_patterns.py` + `config/knowledge/learned_patterns.yaml`; `learning/experiments.py` (abre experimento, fecha com a regra 10%/5%, só vira padrão na 3ª promoção); `cohort_ranking.py`.
- **vidIQ:** `credit_ledger.py` (2.000/mês e 70/dia, persistido) plugado no `CreditBudgetGuard` por `persistent_ledger`.
- **Time:** skill `canal-melhoria-diaria` em `.claude/skills/` e `.hermes/skills/`.

## Verificado
- Testes novos passam (provider 9, ledger vidIQ 11, guard 8, registry +5, auditoria 23, fluxo 18, publicação de capa 8, ranking 11, padrões 22, experimentos, ordem permanente 31).
- Suíte unitária completa (execução do verificador, antes das correções finais): 2865 passaram; 2 falhas, ambas corrigidas depois (`fcntl` direto trocado por `file_locks`; Codex real acionado dentro de um teste, agora desligado no `conftest`).
- Achado importante: três gerações reais do Codex saíram de dentro da suíte antes da correção (cota do ChatGPT; nada foi ao canal).

## Validação real (2026-12-11, só leitura e geração local; nada escrito no canal)
- `medir o canal`: primeira medição real gravada (488 observações; 80 de 357 janelas; faltam 277, rodar de novo). Semana 01–07/12: 3.593 views, 48,6 h, +3 inscritos líquidos (semana anterior: 2.136 views, 34,8 h, +3).
- `auditar as capas`: 639 vídeos; 601 `manual_out30` (regra de data), 25 `spec014`, 13 `desconhecido`; 468 candidatos (live e vídeo), 146 Shorts fora (capa de Short é tarefa do Studio).
- `preparar capas --quantidade 1`: capa gerada pelo Codex em 80 s (1672×941, cortada a 1280×720) para o vídeo `W1bMkC5y3t0` (o de maior audiência fora do padrão). Pacote em `storage/cover_packages/W1bMkC5y3t0/` (capa nova, capa antiga, pacote `READY_FOR_REVIEW`). **Não aplicada.**
- Achado: o `.env` fixava `THUMBNAIL_IMAGE_PROVIDERS=gemini,openai,vidiq` e a OpenAI está sem créditos de API (429); coloquei `codex` na frente (só essa linha; backup do `.env` no scratchpad da sessão).
- Limite conhecido: título e cena vêm do banco genérico de títulos (não do conteúdo do vídeo); o dono deve conferir a capa antes de `aplicar capas` (ex.: "A VILA ESTÁ CERCADA" num vídeo de mira em floresta).

## Pendente
- Decisão do dono: aplicar a capa de `W1bMkC5y3t0` (`aplicar capas`) e, depois, `preparar capas --quantidade N` em lote.
- Rodar a suíte completa de novo depois das últimas mudanças (verificador).
- Ligar o aprendizado à geração: `learned_patterns` em `daily_seo`/`daily_research`/`daily_epic_prompt.pick_style`; abrir experimento ao aplicar capa/metadados (hoje `improve` aplica capas, mas não abre experimento); `medir o canal` real e comparar com o Studio (CA-12 da spec 007); busca/tráfego/retenção do Analytics nos ledgers; `medir redes` com janelas de 24 h, 7 e 28 dias.
- Separar preparar de aplicar em `otimizar o vídeo` (T5.3); hoje `melhorar o canal` só trata capas, e metadados continuam por `otimizar o vídeo <id>`.
- Desfazer de capa (reenviar a capa antiga guardada em `previous-cover.jpg`): o pacote guarda o arquivo, mas a ordem `desfazer capas` não existe.
- **Hermes Agent (decisão do dono):** não instalado. O instalador oficial (`https://hermesagent.com/install.sh`, 1.386 linhas, sha256 `834210f073bf44b46d7831cb909287a5582de9dcad322c76e8fd7a70339faa39`) clona o repositório, instala uv/Node, altera `~/.bashrc`/`~/.profile`, pode pedir `sudo` e instalar um serviço de usuário (gateway). O agente tem o mesmo acesso de arquivos do usuário. Login de modelo (Codex/ChatGPT por código de dispositivo, ou chave) é feito pelo dono. Tarefa agendada: `hermes cron create "<agenda>" "<prompt>" --skill canal-melhoria-diaria --workdir <projeto>`, só roda com o gateway ativo (`hermes gateway install`). Reserva sem Hermes: timer do sistema chamando `melhorar o canal`.
- `hold.json` (`storage/channel_inventory/`): o dono lista vídeos em "Testar e comparar" do Studio (a API não mostra).
- Observação de desenho: `apply_cover` confere a visibilidade depois da escrita (igual a `apply_optimization`).

## Adendo 2026-12-11 (madrugada): capas pelo Gemini gratuito + refino pelo GPT
- **Decisão do dono:** o Gemini gratuito da conta Google é o gerador principal das capas, e o GPT (Codex) refina só os detalhes, sem mexer na estrutura. Sem cobrança.
- **Fato:** imagem grátis do Gemini só existe no app. A API e a extensão de imagem do Gemini CLI exigem billing (`limit: 0` desde 2026-11-18). Há relato não oficial de que o login gratuito do CLI parou em 2026-06-18; isso ainda não foi testado.
- **Feito:**
  - `GEMINI.md` criado antes do CLI; Gemini CLI 0.73.0 instalado (`keytar` e `node-pty` ficaram com scripts de instalação bloqueados);
  - caixa `storage/cover_inbox/<vídeo>/` com `prompt.md` e `referencia.png`; ordem `receber capas`;
  - `image_refine.py`: refino com trava de estrutura (dhash até 20%, luminância até 18, proporção até 0,03), ligado ao `daily_art.generate_daily_art` (`refine=`) e ao `ProviderRegistry.refiner()` (`THUMBNAIL_REFINER=codex`);
  - `CodexQuotaError` (mensagem real de "usage limit") e `CODEX_IMAGE_DAILY_LIMIT`;
  - universo: `nvg.posicao: abaixado`, `prompt_abaixado`, `postura_cabeca`, folha de referência v2 (foto 15 em destaque);
  - a caixa funciona mesmo sem gerador automático, e um vídeo já processado não é regerado.
- **Estado real:** a caixa de `W1bMkC5y3t0` está pronta. O Codex está sem cota até 04:59 e a OpenAI API sem créditos (429).
- **Pendente:**
  - o dono gerar a capa no app do Gemini, salvar como `storage/cover_inbox/W1bMkC5y3t0/gemini.png` e rodar `receber capas` (o refino só roda com a cota do Codex de volta);
  - login do Gemini CLI pelo dono e teste do login gratuito;
  - refino na entrada de `anexar thumbnail` (ainda não ligado);
  - conferência automática da capa pelo Gemini CLI (depende do login).

## Adendo 2026-12-11 (manhã): óculos travado no que o Gemini desenhar
- **Ordem do dono:** o GPNVG-18 é o do Gemini; nenhum outro modelo mexe nele. Motivo: GPT/Codex erraram o óculos várias vezes (quatro cilindros em pé, binóculo, barra torta, cinco tubos).
- **Feito:**
  - o refino proíbe tocar no óculos;
  - `restore_regions` devolve os pixels originais das caixas de `protect.json`;
  - a geração automática de capa por outro modelo fica desligada por padrão (`CAPA_GERACAO_AUTOMATICA`);
  - universo `nvg.travado`/`canonico`; recorte canônico guardado; memória `feedback-gpnvg18-so-gemini`.
- **Capa `W1bMkC5y3t0`:** pacote `package-6c7ba1a9b70f6ea9.json`, com base do Gemini, refino do GPT em duas passadas e a região do óculos devolvida do original. Pronto para `aplicar capas`; **não aplicado**.
- **Pendente:** a capa da live (`preparar a live`, modo `ia_automatica`) ainda gera pelo Codex, que desenha o óculos. A decisão de passar para `prompt_epico` (Gemini) é do dono.

## Adendo 2026-12-11 (manhã): Hermes instalado e rotina diária agendada
- **Instalação:** Hermes Agent instalado pelo instalador oficial conferido (sha256 `834210f0…`), autorizado pelo dono. `~/.local/bin` entrou no `~/.bashrc`. Vieram plugins padrão de mensagens (google, qqbot, weixin, mobile connector), todos sem configuração.
- **Skill:** projeto confiado (`hermes skills trust`); a skill `canal-melhoria-diaria` está ativa.
- **Tarefa diária:** `canal-melhoria-diaria`, todo dia às 08:00 (America/Sao_Paulo), em modo `--no-agent`, chamando `~/.hermes/scripts/canal_melhoria_diaria.sh`, que chama `scripts/hermes_melhoria_diaria.sh` (`melhorar o canal --sombra`). Não usa modelo e não escreve no canal.
- **Gateway:** serviço de usuário `hermes-gateway` ativo, com linger ligado; o agendador está com sinal de vida. Só roda com o PC ligado e o WSL de pé.
- **1ª rotina em sombra (manual, 2026-12-11):**
  - 542 observações novas (89 janelas; faltam 195);
  - 639 capas auditadas;
  - caixas do Gemini preparadas para 15FkdNVoZwM, DOMqzo8HemU, K72QVSC1hzU e PVVLr40twXM;
  - relatório em `storage/improvement/reports/2026-12-11.md`; nenhuma imagem gerada.
- **Pendente:**
  - login do modelo no Hermes (`hermes model`, interativo, pelo dono), só necessário para tarefas com agente;
  - `autorizar melhoria contínua` (dono) para sair do modo sombra;
  - aplicar capas aprovadas para abrir os primeiros experimentos do aprendizado.

## Adendo 2026-12-11 (tarde): Lote 7, prontidão e as skills que fecham as lacunas
- **Feito (T7.1–T7.7):**
  - caixas do Gemini só para Arma Reforger (alias por palavra inteira: "arma" não casa "armadilha") e letreiro tirado do próprio título; em letreiro de 5 palavras ou mais, o par final fica junto ("VISÃO NOTURNA");
  - `experiment_loop.py`: experimento 7 dias antes × 7 dias depois, canal como controle; `aplicar capas` e a rotina abrem um por capa verificada (padrão `cover:<estilo>`); a rotina fecha os vencidos; "desfazer" só é relatado;
  - `market_study.py` + `thumb_market.py` e a ordem nova `estudar o mercado` (só leitura; outliers com piso de 6 h); dicas de capa entram no prompt da caixa, sem tocar no GPNVG-18;
  - `seo_candidates.py`: piores da coorte (idade 7), com descanso de 28 dias, `hold.json` e trava de título;
  - `preparar otimização do vídeo` / `aplicar otimização do vídeo` (pacote com SHA-256 em `storage/optimizations/<id>/latest.json`);
  - testes offline: `tests/conftest.py` desliga Analytics, pesquisa e ytimg e aponta os padrões para um arquivo temporário.
- **Real (só leitura e local):**
  - caixas apagadas: 15FkdNVoZwM, DOMqzo8HemU, K72QVSC1hzU (outro jogo);
  - caixas válidas: PVVLr40twXM (DEFESA DA / AMAZÔNIA), wXra3IiFZyQ (COMBATE NO / J4CKASS), XxNB74lhoko (O REALISMO DESSE MOD / É INSANO), 5jcbP8oSFlc (AVANÇO ENTRE FUMAÇA E / VISÃO NOTURNA);
  - `estudar o mercado`: 20 vídeos, mediana 20 views/h, 6 outliers; nenhuma diferença grande ainda (sem candidatos e sem dicas hoje).
- **Pendente (do dono):** gerar as 4 capas no app do Gemini; `aplicar capas` (W1bMkC5y3t0); `autorizar melhoria contínua`; `hermes model`; decidir `prompt_epico` na capa da live; "pode commitar".
- **Fora deste lote:** termos de busca, tráfego e retenção do Analytics nos ledgers; `medir redes` com 7 e 28 dias; vidIQ dentro da rotina (o estudo aceita a chamada, mas a rotina ainda não passa o cliente).

## Adendo 2026-12-11 (fim da manhã): Hermes conectado ao Claude
- **Feito:** o Hermes usa a Anthropic com o token de assinatura (`claude setup-token`), na conta Claude do dono, aprovada por ele. Modelo `claude-sonnet-5-5`, raciocínio `medium`. Teste `hermes -z` respondeu e listou as skills `canal-melhoria-diaria` e `capas-que-funcionam`.
- **Lições de operação do Hermes:**
  - O login é um programa separado do Claude Code: o Hermes não é uma skill e precisa do seu próprio login.
  - Use um token próprio (`claude setup-token`) em vez de "pegar emprestado" `~/.claude/.credentials.json`, porque os refresh tokens giram e um programa pode deslogar o outro.
  - No menu do `hermes model`, a opção Anthropic fica acima do que cabe na tela: suba com ↑.
  - Token colado cortado (sem `sk-ant-oat01-`) vira `ANTHROPIC_TOKEN` em `~/.hermes/.env` e dá 401 `invalid x-api-key`. Confira o formato sem mostrar o valor.
  - O pool de credenciais tenta a OAuth (`hermes_pkce`) primeiro. O token cortado foi removido com `hermes auth remove anthropic <id>` (limpa o `.env` e suprime a variável); sobra só a OAuth.
- **Pendente:** tarefa semanal com agente (resumo do aprendizado), só com OK do dono.

## Prompt de retomada
"Retome specs/017-melhoria-continua/handoff.md: lotes 0–7 prontos; pendências do dono no último adendo; próximos: Analytics (busca, tráfego e retenção) nos ledgers, `medir redes` 7/28 dias e vidIQ na rotina; commit só com 'pode commitar'."
