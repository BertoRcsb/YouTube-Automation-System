# Handoff — Spec 007 (do volume de cortes para dois vídeos por semana)

Data: 2026-12-06 · Estado: **implementada, verificada e aplicada no canal** (T1 a T18). Falta uso real do ritual semanal, o que é manual e a coleta paga do vidIQ. Nunca push.

## Commits
- `2d64609` spec 007 (cadência, login do vidIQ, medição, testes isolados, teto de IA, pt-BR, transcrição em português).
- Seguinte (T17 + T18 + docs): ver `git log`.

## Feito
- Pesquisa: Analytics do canal, 61 canais do nicho, ranking de games, vidIQ gratuito (`research/`, `research.md`).
- Decisões do dono (2026-12-06): 2 vídeos por semana de até 30 min (quarta e sábado, escolha do dono em 2026-12-07) + 1 Short por dia; ele só aprova título e capa; meta de 500 inscritos e 3.000 horas; só português; editar o canal liberado.
- Código: T1 a T12 (ver `tasks.md`), T2b (renovação forçada na conexão recusada), T17 (limites do vídeo de 30 min), T18 (ordens do canal).
- **Canal editado** em 2026-12-06 por `aplicar o canal` (ordem `channel-branding-45f24aca1bdf-ed9ffbf2c14f`): 20 palavras-chave, descrição nova (665 caracteres) e idioma padrão `pt` (era `en`). Conferido por leitura da API; título e imagem preservados; `preparar o canal` devolve SEM_MUDANCAS.
- Limpeza dos ledgers (T6) com backup em `storage/backups/learning-20261206T224403Z/`.
- Docs: `origins.md`, README, `quickstart.md`, `canal.md`, `.env.example`, `docker-compose.yml`. Memória atualizada (decisões, login do vidIQ, armadilhas da API).

## Verificado
- Suíte inteira: `tests/unit` + integração do fluxo diário, sem falhas; os seis arquivos de aprendizado não mudam ao rodar os testes (CA-01). Última contagem registrada no commit seguinte.
- Revisões de código independentes: sem bloqueio nas três rodadas; achados corrigidos (Short no fim da fonte, janela sem linha do Analytics, desfazer do canal, chave do recibo por pacote, interrupção após envio, validação antes de enviar).
- Escrita real no canal: primeira tentativa desfeita pelo gateway (a API devolve `pt` para `pt-BR`; leitura de confirmação atrasa minutos), corrigida, segunda tentativa `VERIFIED`.

## Pendente
- **Dono (manual):** país de residência, trailer e vídeo em destaque do canal (`canal.md`, seção 4).
- **Primeiros vídeos:** quarta 2026-12-09 (lives de 06, 07 e 08/12) e sábado 2026-12-12 (lives de 09, 10 e 11/12), sugestão 18h e 17h, pelo `quickstart.md`. Escolher o fio nas lives da semana, conferir por quadros, montar (`--gameplay ... --abertura ...` ou `gigante --partes ... --alvo-min 30`), propor 3 títulos, capa, e só então `publicar --publish-at`.
- **Hoje à noite:** encerrar a live com `daily 'live finalizada' --so-encerrar` (já há Short agendado).
- **CA-12, metade real:** rodar `daily 'medir o canal'` e comparar `placar.canal.semana` com o Studio (a primeira carga leva cerca de 8 execuções).
- **vidIQ pago:** depois de 2026-12-13 20:28, por ordem do dono, teto de 120 créditos; revisar `tags_market` e as palavras-chave do canal (`channel_profile.yaml`).
- **Opcional do RF-08 (T8) não entregue:** `PENDENTE / SEM_SLOT_FUTURO` em sessão já limpa com `existing_package_path` (a correção robusta fica em `DailyPublication.publish_existing_candidate`).
- Medir 4 semanas antes de mudar os dias de publicação ou o teto de 1 Short por dia.

## Pontos conhecidos, não corrigidos (decisão consciente)
- Primeira análise de cada fonte antiga é refeita com transcrição em português (20 a 30 min de CPU por live de 2 h).
- A janela de 15 a 45 s do Short automático vale também para `preparar os shorts` pedido à mão; trechos do dono seguem livres.
- Sessão antiga com vídeo privado e horário vencido passa a ser reagendada no próximo horário livre.
- Trava da renovação do token do vidIQ em `<tmpdir>/vidiq-mcp-token-refresh-<uid>.lock` (mover para o diretório do usuário em máquina compartilhada).
- `max_per_day` conta só horários ocupados da agenda; com `start_offset_days: 0` um horário já passado do dia não entra na conta.
- Testes `test_growth_stubs.py` e `test_cli_commands.py` chamam comandos reais sem mock (com keyring real poderiam renovar token pela rede).
- A descrição do canal diz "Lives todos os dias às 21h"; confirme se o horário mudar.
- `before_sha256` do canal cobre o `brandingSettings` inteiro: se o YouTube mudar a URL do banner sozinho, `aplicar o canal` recusa e pede `preparar o canal` de novo.

## Cuidados para quem retomar
- Nunca rodar dois processos do vidIQ ao mesmo tempo. Nenhuma escrita no canal sem `live ativa`, `publicar`, `otimizar o vídeo <id>` ou `aplicar o canal`.
- Leitura do canal atrasa depois de escrita: conferir por mais de uma leitura antes de concluir que algo falhou.
- Comando de teste: `PYTHON_KEYRING_BACKEND=keyring.backends.null.Keyring python3.14 -m pytest tests/unit -q --no-cov -p no:cacheprovider`.

## Prompt de retomada
"Leia CLAUDE.md, origins.md, README.md e specs/007-video-da-semana/handoff.md. A spec 007 está implementada e o canal já foi editado. Siga o Pendente: montar o primeiro vídeo da semana (quarta 2026-12-09) pelo quickstart.md, conferir `medir o canal`, e a coleta paga do vidIQ depois de 2026-12-13 20:28. Use a skill cerebro; não escreva no YouTube sem a ordem exata do dono."
