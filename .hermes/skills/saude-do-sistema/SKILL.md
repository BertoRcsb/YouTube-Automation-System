---
name: saude-do-sistema
description: Use para diagnosticar a saúde do sistema (IAs, relatório diário, preparar a live). Roteiro, erros já vistos, causa e correção.
---

# Saúde do sistema

## Ordem
1. `<py> diagnosticar ia` (não escreve no YouTube, só testa texto e imagem).
2. Ler o último relatório diário (passos PARCIAL/FALHOU).
3. Ler a última `preparar a live`: fonte da copy (`LLM` ou `bank`) e avisos da capa.

## Status
- OK: provedor respondeu.
- ATENCAO: alguns provedores fora, mas há alternativa.
- FORA_DO_AR: CLI ausente ou sem login.
- FALHOU: o provedor respondeu com erro (ver mensagem).
- CRÍTICO só quando nenhum texto ou nenhuma imagem funciona.

## Erros já vistos
- Chave da Anthropic truncada, 401: chave colada incompleta. Dono roda `<py> secrets set <nome>` no terminal e cola a chave inteira (nunca no chat).
- Modelo `gpt-5` descontinuado (404 NotFound): PROPOR AO CÉREBRO trocar o modelo na configuração.
- `gemini-flash-latest` e `gemini-2.5-*` indisponíveis: trocar para um modelo disponível (PROPOR AO CÉREBRO).
- `claude -p` falha dentro de sessão do Claude Code: herda variáveis `CLAUDE_CODE_*`. Rodar com essas variáveis removidas do ambiente.
- OpenAI sem crédito (429 "no credits remaining"): dono põe crédito em https://platform.openai.com/settings/organization/billing/ ou usa outro provedor.
- Copy com fonte `bank`: os LLMs falharam, o título veio do banco local (qualidade menor).

## Corrigido em 2026-12-11 (spec 018; se voltar, algo regrediu)
- `codex-cli` FORA_DO_AR só no agendador do Hermes: o serviço não tem `/home/linuxbrew/.linuxbrew/bin` no PATH. Os scripts em `~/.hermes/scripts/` agora exportam o PATH.
- `claude -p` com "Credit balance is too low" dentro de sessão do Claude Code: o provedor `claude-cli` remove `CLAUDECODE` e `CLAUDE_CODE_*` do ambiente do filho.
- Modelos: OpenAI `gpt-5` → `gpt-5.4-mini`; Gemini `gemini-flash-latest` e `gemini-2.5-*` → `gemini-3.5-flash`. A cadeia padrão é `claude-cli,codex-cli,gemini,openai` (Anthropic fora até a chave ser regravada inteira).
- Pendente do dono: crédito da OpenAI (429) e chave da Anthropic (`<py> secrets set anthropic_api_key`, no terminal).

## Lições do Hermes
- `official_logos_not_attested` na capa é aviso de conferência, não bloqueia sozinho.
- `preparar_capas` FALHOU com "aguardando a imagem do Gemini" é espera do dono, não defeito.
- `medir` PARCIAL com janelas pendentes se resolve rodando `medir o canal` de novo.
- `alcance` com `API_DESATIVADA`: a YouTube Reporting API está desligada no projeto Google; o dono ativa na URL do campo `ativar` (ação única), sem mudar código.
- `preparar_capas` com "outro jogo: fora do universo de capas do canal" ou "já processada (apague processed.json)" é filtro normal, não defeito.
- `SEM_TRECHOS_ELEGÍVEIS` em toda live e `semantic_events` vazio: o leitor de cenas (Qwen2.5-VL via `llama-mtmd-cli`) não está instalado ou o `.env` não tem `DAILY_QWEN_BIN/MODEL/MMPROJ`. Confira `which llama-mtmd-cli` e os 3 caminhos; instalado em 2026-12-12 (modelo 3B, ~130 s por janela, limite de 150 s).
- `live finalizada` baixa a gravação inteira e leva mais de 1 hora: rode em segundo plano com `timeout` de pelo menos 9000 s. Um corte no meio deixa a sessão em `FAILED_RECOVERABLE` com `AGUARDANDO_MÍDIA_ORIGINAL_OU_EXPORTAÇÃO`; rodar de novo retoma o download.
- Depois da meia-noite, `live finalizada` pode pegar uma sessão antiga ainda em `LIVE_ACTIVE` (aconteceu com `2026-12-05-3`). Passe sempre `--session-id` e `--live-id` da live que acabou.
- Descrição de Short automático que começa com "Combate observado no jogo" (rótulo do detector): use `ajustar texto do short <id> --titulo-short ... --descricao ...` antes de publicar.
- Script solto fora da raiz com `load_dotenv()` não acha o `.env`; passe o caminho do `.env` do projeto.
- Gemini com `503 UNAVAILABLE` ("high demand") é pico temporário do provedor, não chave ruim: a cadeia cai para claude-cli/codex-cli. Rode `diagnosticar ia` de novo mais tarde antes de mexer em algo.
- Aviso de vencimento do ChatGPT Plus no diagnóstico: depois da data o `codex-cli` para (texto cai para claude-cli e gemini; capas voltam para a caixa do Gemini). Avise o dono antes, é renovação dele.
- Gemini com status OK mas resposta muito lenta (~57 s em 2026-12-17) conta como OK; só vira problema se a cadeia depender dele (após o vencimento do Plus). Reavalie em outro horário.
- Depois do vencimento do Plus (2026-12-17) o `codex-cli` sai com código 1 e `imagem codex` ainda aparece DISPONIVEL (só checa o binário); não conte com ele para capas até a renovação.
- `CHAVE_TRUNCADA` (anthropic_api_key com 23 caracteres) não trava nada enquanto o `claude-cli` está OK; regravar com `secrets set anthropic_api_key` só importa se o claude-cli falhar.
- Gemini a 66 s em 2026-12-19 (30 s em 12-18) com o codex-cli fora: tendência de piora; avise o dono se persistir, é o único reserva do texto.
- `experimentos` com "sem views no período depois; continua aberto" ou "amostra abaixo do mínimo" é espera (fecha por prazo em `fecha_sem_amostra_em`), não defeito.
- Com codex-cli fora, a cadeia de texto fica com 2 provedores (claude-cli e gemini): se um cair, a live não prepara. Rode `diagnosticar ia` antes de `preparar a live`.
- `medir`/`experimentos` com HttpError 403 "YouTube Analytics API has not been used in project N": é a Analytics API (diferente da Reporting API) desligada no projeto; o dono ativa em `https://console.developers.google.com/apis/api/youtubeanalytics.googleapis.com/overview?project=N` e roda `medir o canal`.
- Se o número do projeto Google nas mensagens de 403 muda de um dia para o outro, o JSON de cliente OAuth foi trocado: ative as APIs no projeto citado na mensagem mais recente.
- Com codex-cli com código 1 e gemini com 503 no mesmo diagnóstico (2026-12-21), só o claude-cli responde: não é crítico, mas rode `diagnosticar ia` de novo antes de `preparar a live`.
- O número do projeto Google ficou igual entre 12-20 e 12-21: as APIs Analytics e Reporting continuam pendentes de ativação pelo dono, não é regressão nova.
- Gemini voltou a 8 s em 2026-12-22 depois de 503 (12-21) e 66 s (12-19): a lentidão era pico do provedor; não troque modelo por uma medição ruim, compare 2-3 dias.
- `medir` com `janelas_devidas` subindo a cada dia (17 em 12-22, 22 em 12-23) e 0 gravadas: backlog acumulando por causa da Analytics API desligada; depois de ativá-la, um único `medir o canal` pode precisar de mais de uma rodada para zerar.
