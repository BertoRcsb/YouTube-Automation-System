# Spec N2 — Recuperação de live interrompida com nova sessão

Base: a71056c + mudanças locais alheias preservadas. Status: proposta para gate Cérebro/Hermes, sem implementação ou efeito remoto.

## Problema e requisitos

A queda da transmissão pode gerar uma nova live já ativa. O pacote aprovado da parte anterior deve ser reaproveitado sem trocar seu binding. Precedente spec 026, partes 2/3: sessão anterior encerrada localmente com --so-encerrar, nova sessão e novo pacote/ordem. Em `DailyPublication.apply_live`, o binding persistido não pode ser redirecionado: manter essa guarda. A recuperação não cria live, não inicia/encerra transmissão remota, não altera original, não publica/promove/agenda derivados, não duplica mídias nem pesquisa/gera arte nova.

| RF | Critério verificável |
|---|---|
| R1 | Fonte explícita e própria, sessão encerrada, último pacote VERIFIED com receipt e digest exatos de metadados e arte aprovada; ordem/snapshot correspondentes. Ausência, divergência ou stale = PENDING, sem alteração do original nem escrita remota. |
| R2 | Alvo explícito e diferente; conta autenticada exata, fonte broadcast concluído (actual_start/end válidos), target único ativo próprio, listagem não truncada/ambígua. Não inferir data/retarget nem falsificar created_at para contornar a guarda de live iniciada antes da preparação. |
| R3 | Nova sessão determinística da relação canal/fonte/alvo, pacote filho imutável com proveniência da sessão/vídeo/digest/receipts originais. Preservar metadados e arte exatos, só título com sufixo FINALIZANDO quando autorizado e couber nos limites; sem truncar/inventar palavras. Sem copiar o clock, timeline, cards, tela final, candidatos, ordens, receipts Studio, fontes ou derivados da sessão original. |
| R4 | Nova ordem explicitamente vinculada a ID do alvo e hash exato do pacote; preflight fresco antes de qualquer escrita, snapshot do alvo e guardas do gateway existentes (claims/readback). `next_live_once` e seleção normal permanecem inalteradas. Não considerar aprovação técnica como autorização remota. |
| R5 | Idempotência: invocação repetida com mesma fonte/alvo/revisão reutiliza sessão/pacote/ordem; conflito ou sessão concorrente não sobrescreve nem retenta em outro alvo. Após interrupção, retomar somente ordem exata. |
| R6 | Resultado factual: preparado local != aplicado, API verified != Studio completo; handoff de operações elegíveis fica pendente, cards/tela final deferidos até replay. Sem credenciais/logs, sem ações remotas nos testes. |

## Plano

1. Criar serviço local de recuperação com validação de proveniência (source last VERIFIED, pacote canônico, SHA-256, ledger finalizado, thumbnail custom aprovada/hash e correspondência de metadados) e construção determinística de filho. Não tocar arquivo/session state anterior. Usar locks de sessão/criação e writes atômicos. Se arte não comprovada, não copiar. Prévia não gera candidato/derivado.
2. Preflight oficial GET somente: canal autenticado exato; consultar broadcast fonte pelo ID, verificar complete e actual_end; listar ativos próprios de forma não truncada; exatamente target solicitado, lifecycle live e channel exato, inicio válido; validar metadados atuais da fonte contra campos remotos projetados na aprovação. Snapshot/readback de arte apenas comprovado por evidência existente, sem alegar hash remoto de imagem transcodificada; divergência evidenciada = PENDING. A seleção não usa data atual nem alteração de created_at. A criação da sessão filho é local; se a fonte ainda não estiver encerrada localmente, encaminhar `daily 'live finalizada' --session-id X --live-id SOURCE --so-encerrar` (sem publicar), somente por ordem própria.
3. CLI proposta: `recover-live prepare --source-session X --target-live Y [--finalizando]` (GETs oficiais + pacote local, sem escrita remota). `recover-live apply --source-session X --target-live Y --package-sha256 HASH` (ordem explícita, conferir pacote e preflight novamente, usar DailyPublication com alvo exato, sem promoção ou criação). Ajuste mínimo em daily_publication register/apply para derivação marcada, alvo exato e revalidação de origem/alvo; nunca habilitar rebind. Handoff Studio existente no retorno, sem alegar UI aplicada.
4. Se necessário, ajuste mínimo de registrador main e workflow; módulos novos separados para evitar interferir nas alterações atuais.
5. Testar por entrypoint real e fixtures locais, sem mocks novos. Provar preparação/recusa e idempotência; API/Studio remotos NÃO EXECUTADOS até acesso autorizado. Validar diff, Ruff, mypy alvo e regressões localizáveis, um processo por vez.

## Tarefas / Hermes portátil

| ID | Req | Ação | Dependência | Estado |
|---|---|---|---|---|
| T1 | R1,R3 | Validador source/clone determinístico e proteção de revisão | Gate do master | BACKLOG |
| T2 | R2,R4 | Preflight read-only e nova ordem vinculada ao target; preservar fluxo normal | T1 | BACKLOG |
| T3 | R4,R5,R6 | CLI prepare/apply e receipts/readback, handoff Studio | T2 | BACKLOG |
| T4 | todos | Casos negativos, entrada real, idempotência e revisão independente | T3 | BACKLOG |
| T5 | todos | Gate, digests, handoff e limites honestos | T4 | BACKLOG |

## Decisão e limites

Escolha: sessão nova/ordem nova, não retarget do binding existente nem reexecução de pesquisa. O modo recuperação de target ativo pré-existente é exceção explícita de identidade/order, não uma alteração da regra de `live ativa`. Nenhum commit/push, rede, credencial, mídia ou escrita remota durante desenvolvimento. Sem alteração de código antes da aprovação desta spec pelo master.
