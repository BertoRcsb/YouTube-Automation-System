# Handoff — Spec 038: recuperação de live interrompida

## Estado real

- Base a71056c + alterações locais revisadas; não foi criado commit/push. Cérebro/Hermes: design N2 aprovado pelo master; implementação e revisão independente concluídas.
- **Causa comprovada:** o fluxo normal vincula ordem e sessão ao primeiro vídeo ativo; rebind é proibido para preservar a transmissão original. Depois de uma interrupção, nova transmissão exige nova sessão/ordem com identidade explícita. Precedente: spec 026, partes 2/3. **Causa da queda/conexão da transmissão real: desconhecida**, não atribuir a software, PS5, internet ou credenciais sem evidência.
- Recuperação implementada em serviço e comando próprios; não modifica a sessão anterior, não cria ou encerra transmissão remota, não copia timeline/clock/candidatos/receipts Studio e não produz/publica derivados.
- Fonte deve ser sessão encerrada e última VERIFIED, com pacote canônico, digest/readback exatos, ordem finalizada, snapshot e arte aprovada. GETs oficiais verificam canal, replay concluído, alvo único ativo e diferente, metadados e readback visual da capa. Falta de prova/stale/conflito = PENDING. Hash aprovado e target exato vinculam a nova ordem; sem retarget automático. A nova sessão é determinística, os retries preservam binding/snapshot e conciliam o crash entre readback e finalização. Arte copia bytes exatos e hash; só modifica o título com sufixo FINALIZANDO quando autorizado e couber no limite.
- API VERIFIED != Studio concluído. Handoff Studio registra pendências, cards/tela final aguardam VOD e evidência; nenhum readback remoto atual é reivindicado.

## Uso operacional

1. Só com uma ordem do dono, encerrar **localmente** a sessão anterior, caso ainda não encerrada, por `.venv/bin/python -m src.interfaces.cli.main daily 'live finalizada' --session-id X --live-id ORIGEM --so-encerrar --no-publish`. Não alterar binding nem publicar.
2. Prévia de origem e título, sem rede, sem criar sessão: `.venv/bin/python -m src.interfaces.cli.main recover-live prepare --source-session X --target-live ALVO --local-only`. Acrescentar `--finalizando` **somente** quando Berto pedir o sufixo. Sem evidência retorna PENDING; PENDING_REMOTE_PREFLIGHT não prova autenticação nem aplicação.
3. Preparação com GETs oficiais autenticados, sem escrita no YouTube: mesmo comando sem `--local-only`. Em RECOVERY_READY_FOR_REVIEW, revisar pacote, título, arte e SHA-256 exibidos. Se fonte/target não comprovados, não inventar ou substituir.
4. Somente após aprovação exata do pacote e target: `.venv/bin/python -m src.interfaces.cli.main recover-live apply --source-session X --target-live ALVO --package-sha256 HASH`. Revalida antes das escritas, mantém ordem idempotente, snapshot/readback; falha ambígua fica PENDING_RECOVERY_READBACK, retomar esta mesma sessão/ordem/hash, jamais outra transmissão.
5. Conferir Studio: `daily 'status da live' --session-id SESSAO_FILHA`; readback assistido específico conforme spec 031, sem assumir editor disponível durante live.

## Evidência

| Tarefa | Gate / resultado |
|---|---|
| T1/R1,R3 | Local: fonte com pacote/digest/ordem/readback, clone determinístico e bytes da sessão original preservados; testes reais em filesystem temporário. |
| T2/R2,R4 | Parser de respostas oficiais recusa canal/ID divergente, multiplicidade, origem ativa, paginação e evidência expirada. **GET remoto real NOT_RUN.** |
| T3/R4–R6 | Entrada CLI real, recusa sem hash, ordem exata, retry idempotente, crash unfinalized/finalized com digest ausente/presente; binding persistido e snapshot imutável. **Escrita API/Studio real NOT_RUN.** |
| T4 | `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 timeout 100 .venv/bin/python -m pytest -o addopts= --noconftest -q tests/unit/test_live_recovery.py`: **17 PASS** (42,16 s); fixture histórica sintética só prova persistência, parser e contrato local, não aceitação externa. |
| T5 | Gate independente combinado da revisão candidata: **126 PASS, 1 skip legado opt-in**; Ruff/format 19 arquivos, mypy 13 arquivos, diff-check PASS. Artefatos verificados no candidato combinado; hash de escopo registrado pelo master. Sem teste externo, autenticação real, publicação, alteração de mídia ou credenciais. |

## Hermes portátil / próximos passos

Quadro real Hermes não verificado nesta sessão; não alegar gravação/estado em serviço externo.

- T001–T003: DONE local (implementação e provas citadas).
- T004: DONE para gates offline da revisão; **BLOCKED/NOT_RUN** para evidência remota, depende de acesso e ordem do dono.
- T005: VERIFIED local; commit/push **PENDENTES DE AUTORIZAÇÃO própria** e consolidação do master. Nada está publicado/implantado em razão deste gate.
- Retomada: use Cérebro e Hermes, leia spec 038 e este handoff, confira o checkout/digest aprovado, peça autorização específica antes de commit/push ou execução remota. Para execução futura, preserve as lives originais e nunca dispense source readback, confirmação do alvo/ordem ou gate Studio por conveniência.
