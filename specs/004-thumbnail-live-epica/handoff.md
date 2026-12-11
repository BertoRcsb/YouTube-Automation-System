# Handoff — spec 004 (capa épica diária da live)

## Feito
- `daily_art.py`: bug `.data` -> `.image_bytes`; `crop_to_canvas` (recorta 16:9, 1280x720, sem desenhar); `text_by_ai` marca resultado/atestação e força `official_logos_verified=False`.
- `daily_epic_prompt.py`: validação da copy, banco de reserva determinístico, prompt épico, `write_daily_copy` (LLM -> banco).
- `daily_thumbnail_ledger.py`: memória em `storage/learning/live_thumbnails.json` (gerados e lives do canal, só leitura).
- `daily_commands._auto_art`: semeia o ledger, evita as 5 últimas capas, escreve a copy do dia, gera a imagem (gemini e openai na ordem do registry), grava `thumbnail-prompt.md` sempre (inclusive em FALLBACK_PROMPT) e registra a entrada `generated:<sessão>` (sem dhash no fallback).
- Testes novos: `test_daily_epic_prompt.py`, `test_daily_thumbnail_ledger.py`, `test_daily_auto_art_epic.py`; acrescentados em `test_daily_art.py`.
- README: parágrafo da capa épica diária.

## Verificado
- `python3.14 -m pytest tests/unit/test_daily_art.py tests/unit/test_daily_epic_prompt.py tests/unit/test_daily_thumbnail_ledger.py tests/unit/test_daily_auto_art_epic.py tests/unit/test_daily_visuals.py tests/unit/test_daily_commands.py tests/unit/test_daily_art_layout.py tests/integration/test_daily_workflow.py -q --no-cov` -> 63 passed, 1 skipped.
- `tests/unit` completa NÃO concluiu: trava em `tests/unit/test_cli_commands.py` (sem relação com esta spec; provável keyring/D-Bus). Com `PYTHON_KEYRING_BACKEND=keyring.backends.null.Keyring`, `--ignore=tests/unit/test_cli_commands.py -k "daily or thumbnail or art or title or session"` -> 496 passed, 1910 deselected.
- ruff e mypy não estão instalados em python3.14: não rodados.
- O guard `DAILY_ART_AI=0` fica no chamador (`execute`), coberto só indiretamente pelo teste de integração que define a variável.

## Pendente
- Logos oficiais em `assets/branding` ausentes (a IA desenha os logos).
- "troca-vida" interpretado como "virada de vida": confirmar com o dono.
- Cota/billing do Gemini e da OpenAI não testados: gerar 1 imagem antes da live.
- Nenhuma execução real de `daily 'preparar a live'` foi feita.
- A capa precisa de conferência de letras e logos pelo dono.
- Sem `assets/thumbnail_references/epic_*.png` o prompt vai sem referências; com referências e OpenAI, o prompt cita imagens que a OpenAI ignora.

## Próximo passo
Testar 1 imagem real com os providers, conferir letras/logos, e só então `preparar a live` real.

## Prompt de retomada
"Retome a spec 004 por specs/004-thumbnail-live-epica/handoff.md: valide uma geração real de capa (1 imagem por provider), confira letras e logos, confirme o sentido de 'troca-vida' com o dono e feche as pendências."
