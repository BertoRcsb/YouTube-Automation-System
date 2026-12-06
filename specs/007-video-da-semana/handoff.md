# Handoff — Spec 007 (do volume de cortes para o vídeo da semana)

Data: 2026-12-06 · Estado: **implementada e verificada** (T1 a T12, mais T2b); falta uso real, as tarefas do dono e o vídeo da semana. Commit local pedido pelo dono em 2026-12-06 ("commitar e editar"); nunca push.

## Feito

- Pesquisa (só leitura): YouTube Analytics do canal, 61 canais do nicho pela API, ranking de games no Brasil, tools gratuitas do vidIQ. Dados em `research/`; resumo em `research.md`. Plano aprovado: `plan-aprovado.md`.
- Decisões do dono (2026-12-06): 1 vídeo da semana + 1 Short por dia; ele só aprova título e capa; meta de 500 inscritos e 3.000 horas; só português.
- Código, cada tarefa com teste que falhava antes (detalhes e desvios em `tasks.md`):
  - T1 testes isolados do storage real (`STORAGE_PATH` temporário em `tests/conftest.py`; `collect_analytics.py` segue a variável).
  - T2/T2b login do vidIQ: guarda a hora do token, renova antes de conectar (`<mcp_url>/token`, só https no mesmo host, trava de arquivo), repete uma vez se a sessão cair e renova à força uma vez se a conexão for recusada com token que a data chama de fresco (relógio atrasado do WSL2).
  - T3 teto de IA de 10 centavos sem variável (`UNLIMITED` tira o teto).
  - T4 pacote novo de derivado declara pt-BR; T5 transcrição em português (idioma entra na chave do cache).
  - T7 `post_live` no YAML (padrão só Shorts, 1 por live) e `shorts.max_per_day: 1`; T8 horário passado nunca é reaproveitado.
  - T9 Short automático = confronto confirmado de maior pontuação, 15 a 45 s, começando 1 s antes; T10 `--abertura` (8 a 15 s, `00:00 Abertura`); T11 `tarefas_studio` com "Vídeo relacionado".
  - T12 ordem `medir o canal` (`age_metrics.py`): grava 2, 7 e 28 dias por vídeo público e imprime o placar.
- Limpeza (T6) aplicada: `video_performance` ficou com 16 chaves e `channel_performance` com 34; 124 pastas de teste de `storage/analytics/` movidas. Backup restaurável em `storage/backups/learning-20261206T224403Z/`.
- Docs: `origins.md`, README, `.env.example`, `docker-compose.yml`, `canal.md`, `quickstart.md`. E-mails de terceiros da pesquisa trocados por `<email>`.
- Memória: decisões da spec 007, causa da queda do login do vidIQ e armadilha de medir o canal sem filtrar vídeos privados.

## Verificado

- Suíte inteira antes das três correções finais: `tests/unit` 2683 passaram, 5 pulados, 0 falhas; `tests/integration/test_daily_workflow.py` 18 passaram, 1 pulado; SHA-256 dos arquivos de `storage/learning/` igual antes e depois (CA-01).
- Revisão de código por três revisores (travas e regressão; correção e bordas; testes e spec): sem bloqueio. Corrigidos: Short automático perto do fim da fonte, guarda de capítulos vazios com abertura, janela sem linha do Analytics (ver resultado da suíte final abaixo).
- Simulação e aplicação da limpeza conferem com a medição anterior (868 de 884 chaves; 7 de 41; 124 de 126 pastas).

## Pendente

- **Dono, no Studio (~5 min):** `canal.md` (palavras-chave, país e idioma do canal, descrição, trailer). Depois, "confere o canal" para eu ler pela API.
- **CA-12, metade real:** rodar `daily 'medir o canal'` e comparar `placar.canal.semana` com o período personalizado do Studio. A primeira carga leva cerca de 8 execuções (limite de 30 consultas por vez).
- **Primeiro vídeo da semana** pelo `quickstart.md`. Nova tarefa **T17**: o dono quer 25 a 30 min com trechos de 2 a 3 lives; o gate de publicação aceita gameplay de no máximo 1500 s e o montador gigante usa 45 a 75 min. Para 30 min é preciso ajustar `GAMEPLAY_MAX` (`daily_media_limits.py`) e o gate de `daily_publication.py`, com teste, e escolher trechos contínuos em ordem cronológica (picos soltos não viram história).
- **vidIQ pago (T16):** depois de 2026-12-13 20:28, por ordem do dono, teto de 120 créditos; revisar `tags_market` e as palavras-chave do canal com o resultado.
- **Opcional do RF-08 (T8) não entregue:** o ramo que devolve `PENDENTE / SEM_SLOT_FUTURO` em vez de publicar na hora, em sessão já limpa com `existing_package_path`. Motivo no `tasks.md`; a correção robusta fica em `DailyPublication.publish_existing_candidate`, onde a privacidade remota é conhecida.
- Fila atual: 9 vídeos longos privados agendados até 2026-12-10 (do pipeline antigo); ficam como estão.

## Pontos conhecidos, não corrigidos (decisão consciente)

- A primeira análise de cada fonte antiga é refeita com transcrição em português (20 a 30 min de CPU por live de 2 h); o cache sem idioma não vale mais.
- A janela de 15 a 45 s do Short automático vale também para `preparar os shorts` pedido à mão; trechos do dono seguem livres.
- Sessão antiga com vídeo privado e horário vencido passa a ser reagendada (antes ficava pendente para sempre); o pacote novo gera uma ordem nova.
- A trava de renovação do token fica em `<tmpdir>/vidiq-mcp-token-refresh-<uid>.lock`; em máquina compartilhada convém mover para o diretório do usuário.
- `max_per_day` conta só horários ocupados da agenda; com `start_offset_days: 0` um horário já passado do dia não entra na conta.
- Testes `test_growth_stubs.py` e `test_cli_commands.py` chamam comandos reais sem mock (com keyring real poderiam renovar token pela rede).
- Sessão `2026-12-06-1` foi criada às 19:43 (horário de Brasília) pelo dono; esta sessão não a tocou.

## Cuidados para quem retomar

- Nunca rodar dois processos do vidIQ ao mesmo tempo. Nenhuma escrita no canal sem `live ativa`, `publicar` ou `otimizar o vídeo <id>`.
- Comando de teste: `PYTHON_KEYRING_BACKEND=keyring.backends.null.Keyring python3.14 -m pytest tests/unit -q --no-cov -p no:cacheprovider`.

## Prompt de retomada

"Leia CLAUDE.md, origins.md, README.md e specs/007-video-da-semana/handoff.md. A spec 007 está implementada e verificada. Siga o Pendente: T17 (vídeo da semana de 25 a 30 min com várias lives), conferência do placar com `medir o canal`, e a coleta paga do vidIQ depois de 2026-12-13 20:28. Use a skill cerebro; não escreva no YouTube sem a ordem exata do dono."
