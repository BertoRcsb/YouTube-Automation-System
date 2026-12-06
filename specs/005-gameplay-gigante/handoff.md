# Handoff — spec 005 (gameplay gigante)

## Feito

- `src/application/services/daily_gameplay_gigante.py` (novo):
  - T1: `select_best_moments` (regra 10%/60%, trechos de 20 a 240 s, junção de vizinhos a menos de 5 s,
    sem sobreposição, ordem cronológica, exceções registradas em `share_exceptions`) e `score_part`
    (reaproveita `daily_media._analysis`, janelas de atividade, exclusões de baixo valor e janelas de
    menu/Game Master corroboradas).
  - T2: `render_multi_source`: unidades de até 10 trechos por fonte, re-encode com o perfil de
    `daily_media._render_linear`, junção final por cópia de stream (ou um re-encode quando os perfis
    diferem), retomada por manifesto (hash + ffprobe) e remoção de artefato divergente.
  - T3: sessão `compilacao-AAAA-MM-DD-N`, candidato `gameplay` com fontes e sha256, linha do tempo de
    edição, capítulos por parte e por trecho, título sem marcador provisório, descrição com o link de cada
    live, tags dentro do orçamento, capa da live com GAMEPLAY quando houver atestado.
  - T4: `prepare_gameplay_gigante` (parte pendente não bloqueia; `AGUARDANDO_VOD` sem erro).
- `src/application/services/daily_media.py`: só extraiu `_low_value_marks` e `_mark_low_value` (mesmo comportamento).
- `src/interfaces/cli/daily_commands.py`: ordem `preparar a gameplay gigante`, opções `--partes`,
  `--alvo-min` e `--reabrir`; avisos por parte pendente em `_emit`.
- `tests/unit/test_daily_gameplay_gigante.py` (novo, 32 testes) e seção no `README.md`.

## Verificado

- `PYTHON_KEYRING_BACKEND=keyring.backends.null.Keyring python3.14 -m pytest tests/unit/test_daily_gameplay_gigante.py tests/unit/test_daily_media_service.py tests/unit/test_daily_commands.py tests/unit/test_daily_art.py tests/unit/test_daily_vod.py tests/integration/test_daily_workflow.py -q --no-cov`: 112 passaram, 1 pulado.
- O mesmo conjunto mais `test_daily_research_service.py` e `test_daily_title.py`: 134 passaram, 1 pulado. Base antes das mudanças (sem os testes novos): 102 passaram, 1 pulado.
- ruff e mypy não rodados (não instalados no python3.14).
- Fontes sintéticas curtas (ffmpeg) em `tmp_path`; nenhuma sessão real nem `storage/` foi tocado.

## Pendente

- Execução real com os VODs das partes (quando todas estiverem prontas) e medição do tempo de render de 60 min.
- Cobertura real de `score_part` com uma análise de VOD de verdade (testes usam análise simulada).
- Atualizar a tabela de comandos do `origins.md` com a ordem nova (não pedido nesta tarefa).

## Decisões a conferir

- `publicar` sem `--session-id` escolhe a sessão elegível mais recente; a compilação passa a concorrer.
  Use `--session-id compilacao-...` para publicar só ela.
- `live_id` da compilação é o da primeira parte usável (exigido pelas travas de publicação, que não foram alteradas).
- Abaixo de 45 min de trechos bons a ordem não renderiza (`TRECHOS_INSUFICIENTES`) e explica o motivo.
- A análise de cada parte roda no `media/` da sessão da parte, para reaproveitar o cache da análise existente.
- Busca de VOD faltante usa `wait_seconds=0` para não prender a ordem numa parte em `post_live`.

## Próximo passo

Quando os VODs estiverem prontos: `daily 'preparar a gameplay gigante' --partes <s1>,<s2>`; conferir o
candidato, anexar capa se faltar e só então `publicar --session-id compilacao-...`.

## Prompt de retomada

"Leia CLAUDE.md, origins.md, README.md e specs/005-gameplay-gigante/{spec,handoff}.md. A spec 005 está
implementada e testada com mídia sintética. Falta a execução real com os VODs prontos e a revisão do
candidato; não escreva no YouTube sem `publicar`."
