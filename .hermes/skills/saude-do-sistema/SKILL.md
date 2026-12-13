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
