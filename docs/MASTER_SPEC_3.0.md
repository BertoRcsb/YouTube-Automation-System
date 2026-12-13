# MASTER SPEC 3.0 — Controle de execução

Este arquivo consolida a ordem executiva aprovada pelo proprietário e o
controle persistente da execução. A implementação preserva `origins.md` como
contrato canônico: preparação é local; escrita remota exige `READY_FOR_REVIEW`,
ordem exata (`live ativa` ou `publicar`), OrderLedger, Gateway e readback.

## Decisões vinculantes

- O Master decide arquitetura, dependências, integração e aceitação.
- Subagentes econômicos escrevem somente dentro do ownership recebido.
- Nenhum agente fabrica ordem, aprovação, métrica ou evidência.
- Edge autenticado + Windows UI Automation é a única base Studio; Playwright
  não será introduzido.
- vidIQ é opcional e nunca bloqueia a preparação.
- Exclusão remota permanece desabilitada neste escopo.
- Testes simulados protegem contratos, mas não são prova de operação remota.
- Toda capacidade é classificada como `VERIFIED`, `PARTIAL`, `UNVERIFIED`,
  `HANDOFF` ou `NOT_APPLICABLE` conforme evidência real.

## Execução atual

| ID | Workstream | Dependência | Executor | Estado | Evidência/critério |
|---|---|---|---|---|---|
| WS01 | Autoridade e OrderLedger | Contratos atuais | Agente econômico | VERIFIED (contrato local) | `resume-run` exige ordem prévia; ordem, canal, run, manifesto, hashes e intents são revalidados; tentativas e IDs remotos persistem |
| WS02 | Gateway e escritas remotas | WS01 | Agente econômico | PARTIAL | `resume-run` usa Gateway, recibos, readback, privacidade e playlist; escrita remota real não foi executada nesta ordem |
| WS03 | Studio UIA | Transporte existente | Master | PARTIAL | PowerShell/Edge acessíveis no runner confiável; controles de escrita e readback seguem não comprovados |
| WS04 | Shorts e revisão audiovisual | Nós atuais | Agente econômico | PARTIAL | Auditoria automática vincula fonte, frames, timestamps e render; candidatos reais seguem sem decisão humana/QC final |
| WS05 | Vídeo longo local | FFmpeg/FFprobe | Agente econômico | PARTIAL | KEEP/CUT, SRT e marcadores validados em 12 testes; demonstração real ainda não executada |
| WS06 | SEO MAX/Thumbnail | Providers existentes | Agente econômico | PARTIAL | Pesquisa/proveniência e contexto de aprendizado integrados; preparação real nova ainda não executada |
| WS07 | Aprendizado contínuo | Analytics/ledgers | Agente econômico | VERIFIED (ciclo local) | 79 testes focados passaram; observação persistida foi recuperada e aplicada ao contexto de preparação |
| WS08 | Live e integração operacional | WS01/WS02/WS06 | Master | PARTIAL | Short real em REVIEW_REQUIRED com zero writes; sessão live histórica não está disponível nesta raiz |
| WS09 | Testes e regressões | Todos | Master + AG05 | PARTIAL | 178 testes focados passaram e 5 foram ignorados; PostgreSQL não acessível; suíte ampla interrompeu em E2E legado e integração sem banco |

## Ondas e caminho crítico

Onda 1: WS01, WS03, WS04, WS05, WS06 e WS09 em paralelo, respeitando
ownership. Onda 2: WS02, WS07 e WS08 iniciam assim que seus contratos diretos
estiverem disponíveis. Onda 3: revisão do Master, integração, correções
econômicas e validação real. O caminho crítico é WS01 → WS02 → WS08; WS03 e os
workstreams locais podem avançar em paralelo.

## Regra de evidência

Cada entrega deve registrar arquivos modificados, testes executados, evidência
operacional e impedimentos comprovados. Um método ou teste verde isolado não
eleva o estado de uma capacidade remota a `VERIFIED`.

## Handoffs comprovados

**WS03 / UIA — PARTIAL.** O sandbox do agente ainda falhou com
`UtilBindVsockAnyPort`, mas a sonda no runner confiável passou com
`UIA_TRANSPORT_OK` e encontrou uma janela Edge autenticada com título do Studio.
Ainda não há evidência individual de salvamento/readback de controles; nenhum
write remoto foi tentado.

**WS01 — VERIFIED localmente, fronteira de identidade ainda limitada.** O
`resume-run` não fabrica autorização e revalida o pacote no Gateway. O ledger
continua sendo JSON local e não impede um processo com as mesmas permissões de
registrar uma ordem; a separação forte entre proprietário e executor ainda não
foi comprovada.

**WS05 / demonstração real — UNVERIFIED.** O fluxo remapeia capítulos, SRT e
marcadores pelos intervalos KEEP/CUT, preservando a fonte. A gravação real de
2h10 existe, mas não foi associada a um plano long-form autorizado para render.

**WS02 / `resume_run` — PARTIAL.** O caminho novo exige `--order-id` e passa
por `PublicationGateway`. Quatro testes históricos ainda chamam o fluxo legado
bloqueado por `legacy_write_gate`; eles não são evidência de falha do caminho
novo. Nenhuma chamada remota ocorreu.

**WS09 / suíte completa — PARTIAL.** No runner confiável, 1.348 unitários
passaram antes de uma correção posterior de idempotência; os grupos corrigidos
passaram isoladamente. A execução completa ainda precisa ser repetida após essa
última correção. O primeiro bloqueio de integração é ambiental: PostgreSQL não
abre socket e o banco Alembic está em `003` contra head `006`.

**WS07 / PostgreSQL — HANDOFF de ambiente.** Os testes de integração não
conseguiram abrir o socket PostgreSQL (`PermissionError: Operation not
permitted`) e a fixture Alembic encontrou banco em revisão `003` enquanto o
head é `006`. Unitários e APIs passaram no runner confiável; não foi feita
migração destrutiva nem alterado banco externo.

## Evidências desta execução residual

- Runner confiável: `powershell.exe` retornou `UIA_TRANSPORT_OK` e identificou
  uma janela real do Edge com YouTube Studio autenticado.
- A varredura UIA somente leitura encontrou o frame/janela do Edge, mas não
  expôs controles web de related video, comentários, cards ou tela final no
  estado ativo; nenhum seletor ou operação de salvamento foi declarado como
  funcional.
- Testes focados após integração: **178 passed, 5 skipped**; `py_compile` dos
  módulos alterados passou com cache temporário; `git diff --check` do escopo
  passou.
- Migrações: **3 testes do grupo passaram e 3 foram ignorados** por ausência de
  `DATABASE_TEST_URL`; a cadeia real 003→006 não foi executada porque não há
  PostgreSQL acessível em `127.0.0.1:5432`.
- Validação operacional somente leitura: sessão `live-2026-11-19` está em
  `VERIFIED`; `live-shorts status lY9OkVyrxrU` mostra 3 candidatos elegíveis,
  estado `REVIEW_REQUIRED`, `publication_authorized=false` e `remote_writes=0`.
- A janela Edge foi encontrada, mas o documento Studio estava descartado e a
  árvore UIA expôs apenas a casca do navegador; nenhum controle remoto foi
  salvo ou declarado funcional.
- O Short real `lY9OkVyrxrU` continua corretamente em `REVIEW_REQUIRED`: não
  existe `review_decisions.json`, render auditado ou QC suficiente; a auditoria
  automática não concede revisão humana nem autorização de publicação.
- Nenhuma publicação, agendamento ou alteração remota foi executada.

## Continuação executada em 2026-11-20

- `resume-run` foi tornado síncrono no limite do Gateway; as chamadas OAuth
  assíncronas permanecem isoladas em `asyncio.run`, eliminando o aninhamento
  que quebrava a retomada. Testes do novo limite e do Gateway: **11 passed**.
- `node_finalize` agora carrega os artefatos opcionais de pesquisa/licença do
  workspace quando o estado não fornece caminhos explícitos. O golden path
  correspondente passou: **2 passed**.
- O grafo de Shorts agora encerra quando a revisão retorna bloqueios, em vez
  de avançar indevidamente para renderização. Testes focados: **22 passed**.
- A extração de frames passou a buscar amostras por timestamp. Na mídia real
  `storage/live_capture/lY9OkVyrxrU/source.mp4` (7849,95 s, 1920x1080/60),
  foram extraídos **24 frames**, cobrindo **0,00–7849,95 s**.
- Uma preparação long-form real foi executada até análise, renderização,
  SEO e thumbnail. O render final foi produzido em
  `storage/rendered/longform-lY9OkVyrxrU-retry-20261120/final.mp4`, mas a
  auditoria bloqueou `READY_FOR_REVIEW` por score de thumbnail/publicação,
  diagnóstico interno exposto no pacote e intervalo temporal inválido.
  Estado: `PARTIAL`, não aprovado automaticamente.
- Um PostgreSQL descartável isolado foi iniciado na porta 55432. A validação
  confirmou que o pacote local `alembic/` não executa a cadeia real: o banco
  permanece vazio e `alembic.command` não existe. Isso é um bloqueio técnico
  reproduzido, não uma migração mascarada; o container foi encerrado sem tocar
  no banco operacional.
- A suíte integrada focada desta rodada passou: **59 passed**. Os E2E
  legados agora usam `OwnerOrder` local/fake; os restantes falham em gates de
  qualidade internos, não por bypass de autorização.
