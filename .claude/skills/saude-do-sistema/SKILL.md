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
