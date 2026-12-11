# Plano — do volume de cortes para o "vídeo da semana" (spec 007)

## Contexto

Pedido do dono (2026-12-06): analisar o que der do vidIQ e os maiores canais de games, principalmente de Arma Reforger, e planejar e aplicar melhorias no canal BertoRCSBPlays (181 inscritos).

Por que mudar: o canal publica muito e cresce pouco. Em 90 dias foram 24.087 views, 437 horas assistidas e 30 inscritos líquidos. O nível de 500 do Programa de Parcerias pede 500 inscritos e 3.000 horas em 12 meses; no ritmo atual seriam cerca de 1.640 horas e 120 inscritos por ano.

Resultado esperado: menos vídeos e melhores, com medição de verdade para saber se funcionou.

## O que foi medido (2026-12-06)

Fontes: YouTube Analytics do canal (90 dias), API do YouTube (uploads públicos do canal e 61 canais do nicho, 150 uploads cada), ranking de games em alta no Brasil, tools gratuitas do vidIQ. Dez agentes leram os dados e um crítico cruzou os resultados.

| Formato do canal (públicos, 90 dias) | Por semana | Mediana de views | % das views | % das horas | Inscritos |
|---|---|---|---|---|---|
| Lives (1h43) | 4,6 | 76 | 20% | 86% | 14 |
| Shorts (26 s) | 5,7 | 175 | 71% | 6% | 12 |
| Vídeos de 4 a 25 min (cortes e gameplay automáticos) | 1,6 | 42 | 9% | 7% | 4 |

- **Nicho PT-BR:** quem cresce publica de 0,5 a 1,6 vídeo editado por semana, de 19 a 38 min, com mediana de 18 mil a 126 mil views (Operador Rigoroso, O Gustav Existencial, Leocharada). O Alves, com 28 vídeos, tem mediana de 4.730.
- **Volume não cresce:** canais de live diária em console ficam em dezenas de views (Gamer LevelUp 22, The Arma Ranger 27). Em 18 canais com os dois formatos, a live tem mediana de 2 a 10 vezes menor que o vídeo editado.
- **O que os vídeos que estouram têm:** uma história com começo e fim, primeira pessoa ou papel definido, poucos contra muitos, identidade brasileira ou do servidor, e começam pela ação.
- **Shorts:** pares PT-BR fazem de 366 a 785 de mediana; o canal faz 175. Os que rendem têm de 15 a 45 s e um único momento.
- **Busca:** só "arma reforger ps5" traz tráfego (294 de 2.404 views de busca). As palavras-chave do canal estão vazias.
- **Pipeline:** cada live prepara até 5 Shorts, 3 cortes e 1 gameplay, sem teto. Há 9 vídeos longos privados na fila, saindo 2 por dia até 10/12.
- **Medição quebrada:** rodar os testes grava dados falsos em `storage/learning/` (868 de 884 chaves de `video_performance.json` são de teste). Nenhuma mudança é avaliada hoje.
- **Defeitos achados de passagem:** o Whisper escolhe o idioma sozinho (uma sessão saiu transcrita em sueco); um upload saiu sem idioma e o YouTube marcou o áudio como inglês; o teto de US$ 0,10 por dia de IA não vale quando a variável de ambiente falta.
- **vidIQ:** saldo 0 de 2.000 créditos até 13/12 às 20:28. O login caía a cada 30 minutos porque a renovação do token nunca era tentada; a renovação manual funcionou.

Limites: a amostra privilegia quem deu certo; não há CTR nem retenção dos concorrentes; título e views são correlação. Por isso o plano mede antes de concluir.

## Decisões do dono (2026-12-06)

1. **Volume:** 1 vídeo da semana e 1 Short por dia; cortes e gameplay automáticos por live deixam de sair.
2. **Edição:** o dono só aprova título e capa; o arco e a montagem são propostos na sessão.
3. **Meta:** inscritos e horas até o nível de 500; as lives continuam.
4. **Idioma:** só português.

## O que muda

- **`live finalizada`** passa a preparar e agendar 1 Short por live, no máximo 1 por dia, escolhido pelo melhor momento confirmado, de 15 a 45 s.
- **Vídeo da semana** (domingo às 17h): 20 a 25 min de um único arco de uma live, com abertura de 8 a 15 s no melhor momento. Feito com a ordem que já existe (`preparar a gameplay --gameplay ...`) mais uma opção nova de abertura; eu escolho o arco e proponho 3 títulos; o dono escolhe e dá `publicar --publish-at`.
- **`medir o canal`** (ordem nova, só leitura no canal): grava views e minutos de cada vídeo com 2, 7 e 28 dias e imprime o placar da semana.
- **vidIQ** fica logado sozinho; a coleta paga roda em 13/12 por ordem do dono.
- **Canal:** palavras-chave e descrição prontas para o dono colar no Studio (2 minutos), sem abrir nova escrita por API.

## Execução em lotes

Método do cérebro: nível N3 enxuto. Código só depois da spec gravada; testes falham antes e passam depois; executores baratos por tarefa, verificador por lote, handoff ao fim de cada lote.

### Lote 0 — Spec 007 e registros
- Gravar `specs/007-video-da-semana/`: `spec.md`, `research.md` (tabelas e fontes desta pesquisa), `plan.md`, `tasks.md`, `quickstart.md` (ritual semanal) e `handoff.md`.
- Atualizar `origins.md` e `README.md`: formatos do pós-live vêm da configuração; ordem `medir o canal`; opção `--abertura`.
- Passar a spec pelo agente `revisor` antes de codar.

### Lote 1 — Fundação (tarefas independentes, em paralelo)
| # | Tarefa | Onde | Reaproveita |
|---|---|---|---|
| T1 | Testes param de gravar no storage real | `src/application/use_cases/analytics/collect_analytics.py:36-43` (`storage_path` passa a seguir `STORAGE_PATH`); `tests/conftest.py` (fixture que aponta para pasta temporária); 5 testes em `tests/unit/test_collect_metrics.py` | padrão de `ledger_store.py:33-35` |
| T2 | Login persistente do vidIQ: guardar a hora do token e preservar o refresh token; renovar antes de conectar; repetir uma vez se a sessão cair | `src/infrastructure/vidiq/token_storage.py:44-56`; `oauth.py` (nova `refresh_stored_tokens`, endpoint `<mcp_url>/token`, só no mesmo host); `mcp_client.py:159` e `:248` | `SecretProviderMcpTokenStorage`, `file_lock`, `httpx` |
| T3 | Teto de IA de 10 centavos por padrão | `src/application/services/daily_agents.py:48` | — |
| T4 | Uploads derivados declaram pt-BR | montagem do pacote em `src/application/services/daily_workflow.py:1086-1115` | campo `language` do perfil em `series_templates.yaml` |
| T5 | Transcrição sempre em português | `src/application/services/daily_media.py:183-194` (`_ANALYSIS_KEY_FIELDS`, `_analysis`) | `local_content_analysis.py:158` já aceita idioma |
| T6 | Limpar os dados de teste dos arquivos de aprendizado, com backup em `storage/backups/` (depois de T1) | `storage/learning/video_performance.json`, `channel_performance.json`, 124 pastas em `storage/analytics/` | execução única, com listagem antes de apagar |

### Lote 2 — Cadência, Shorts e abertura
| # | Tarefa | Onde | Reaproveita |
|---|---|---|---|
| T7 | Formatos e quantidade por live na configuração; teto por dia | `config/knowledge/publication_schedule.yaml` (`post_live: {formats: [shorts], shorts_per_live: 1}`, `shorts.max_per_day: 1`); `src/application/services/publication_schedule.py:30` (`assign_slots`, nova `post_live_policy`); `src/application/graphs/daily_graph.py:23,187,216` | `load_schedule`, `prepare_media(kinds=...)`. Sem a chave nova, o comportamento antigo fica igual |
| T8 | Horário antigo só é reaproveitado se ainda for futuro; caminho automático nunca publica na hora | `daily_graph.py:99-102`; `daily_workflow.py:1013-1018` | `MIN_LEAD`. `publicar --privacy public` explícito não muda |
| T9 | Short do dia: melhor momento confirmado (não o primeiro), 15 a 45 s, começando 1 s antes da ação | `daily_media_limits.py`; `daily_media.py:385` (`_activity_moments`), `:682`, `:691` (`_rank_short_moments`) | `combat_activity` em `daily_gameplay_gigante.py:235`. Trechos do dono (`--trecho`) continuam livres |
| T10 | Opção `--abertura HH:MM:SS-HH:MM:SS` na gameplay escolhida pelo dono: 8 a 15 s no início, pode repetir um momento do arco, capítulos deslocados | `src/interfaces/cli/daily_commands.py:103,295,452`; `daily_media.py:751` (`_owner_cut_moments`) | render e capítulos existentes; limite de 1.500 s do formato |
| T11 | Lista de tarefas do Studio: "Vídeo relacionado" de cada Short apontando para o vídeo da semana, e playlist do vídeo | `daily_studio.py:57`; `daily_publication.py:948-952`; `daily_workflow.py:1173` | lista de pendências que o `publicar` já imprime; nada é escrito por API |

### Lote 3 — Medição
- **T12** Ordem `medir o canal`: novo `src/application/services/learning/age_metrics.py`; entrada em `daily_commands.py:137` (`parse_order`). Lê o YouTube Analytics (`youtube_analytics_client.py:28`), grava por vídeo público as idades 2, 7 e 28 dias nos seis arquivos existentes e imprime o placar: inscritos, horas, mediana por formato na mesma idade e os 5 melhores. Dado ausente fica ausente, nunca zero. Não roda dentro de `preparar a live`.

### Lote 4 — Canal (sem código)
- **T13** Entregar `specs/007-video-da-semana/canal.md` com palavras-chave (até 500 caracteres, começando por "arma reforger ps5") e descrição (até 1.000). O dono cola no Studio; eu confiro por leitura na API.
- **T14** Fila de 9 vídeos longos até 10/12: fica como está. Se o dono preferir, ele tira os mais fracos da agenda no Studio.

### Lote 5 — Primeiro vídeo da semana (alvo: domingo 13/12, 17h)
- Escolher o arco nas lives da semana com a análise já em cache e revisão por quadros.
- Rodar `preparar a gameplay --gameplay ... --abertura ...` (local).
- Propor 3 títulos na voz de quem viveu a cena, só com o que o vídeo mostra, e o prompt da capa no estilo aprovado.
- Aplicar o título escolhido com `scripts/apply_editorial_review.py` (local). O dono dá `publicar --publish-at`.

### Lote 6 — vidIQ pago (13/12, depois das 20:28)
- Por ordem do dono, com teto de 120 créditos: palavras-chave em português e inglês, vídeos fora da curva, mudanças de título e capa que funcionaram, canais parecidos e o que o público pede nos comentários.
- Resultado em `specs/007-video-da-semana/research-vidiq.json`; revisar a ordem de `tags_market` e as palavras-chave do canal.

## Escritas no canal

O código deste plano não cria nenhuma escrita nova no canal. Continuam valendo só as ordens do dono:

- `live finalizada`: mesma autorização de hoje, com menos itens (1 Short por live).
- `publicar --publish-at`: o vídeo da semana, depois de aprovado.
- Palavras-chave e descrição do canal: o dono cola no Studio.
- Coleta paga do vidIQ: ordem em 13/12.

## Verificação

- Suíte de testes inteira antes e depois; o hash dos seis arquivos de `storage/learning/` não muda ao rodar os testes.
- Cada tarefa tem um teste que falha antes: teto por dia empurra o segundo Short para o dia seguinte; sem a chave `post_live` saem os três formatos de hoje; token vencido faz a renovação em `/mcp/token`; pacote novo declara pt-BR; Short automático tem de 15 a 45 s; abertura aparece em `00:00` e os capítulos deslocam.
- Regressão: `live ativa`, `publicar`, `otimizar o vídeo` e `preparar os cortes` pedidos à mão continuam iguais.
- `vidiq-doctor` duas vezes com mais de 30 minutos de intervalo, sem navegador e sem gastar créditos.
- `live finalizada --no-publish` numa sessão real: 1 candidato de Short, nenhum corte.
- `medir o canal`: os totais de uma semana batem com a leitura manual do Analytics.
- Metas para comparar em 28 dias (base de 2026-12-06): vídeo longo com mediana de 42 views, Short com 175, 30 inscritos líquidos e 437 horas em 90 dias.

## Fora de escopo, com o motivo

- Tradução para inglês: decisão do dono.
- Título por IA e escolha automática do arco: o dono aprova título e capa e o arco é escolhido na sessão; automatizar só depois de 2 ou 3 vídeos medidos.
- Fala do esquadrão no título do Short sem revisão: risco de transcrição errada em título público.
- Palavras-chave do canal e playlists por API: a tarefa manual leva minutos e não abre nova superfície de escrita.
- Regra automática de promoção de 10% e teto semanal: sem amostra suficiente num canal de 181 inscritos.
- Usar a coleta do vidIQ nas lives sem ordem por sessão: contraria "vidIQ só por ordem".

## Riscos

- Menos Shorts pode reduzir as views no curto prazo (eles são 71% das views). A medição de 28 dias decide se o teto de 1 por dia fica.
- Short automático depende de evento confirmado; sem ele não sai Short naquele dia, como já acontece hoje.
- A hipótese central (história rende mais que montagem) vem de canais maiores; o primeiro vídeo da semana é o teste.
