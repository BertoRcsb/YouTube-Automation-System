# Constituição — YouTube Automation System
Versão: 1.0 · Ratificada em: 2026-12-01 · Última alteração: 2026-12-01

## I. Spec primeiro (fixo)
Nenhuma implementação sem spec aprovada com o quê, por quê e pronto-quando verificável.

## II. Permissão explícita (fixo)
Nada que altere estado remoto acontece sem a ordem autorizadora exata do proprietário (`origins.md`).

## III. Verificação com evidência (fixo)
Toda tarefa termina com evidência: teste que passou, saída de comando, diff.

## IV. Qualidade de código
Mudança mínima. Teste falha antes e passa depois. Padrões do repositório prevalecem.

## V. Arquitetura e stack
Python 3.14 em `.venv`, Clean Architecture. O kernel LangGraph (`src/application/graphs`) orquestra;
os nós embrulham serviços existentes. Somente o grafo de publicação importa o cliente do YouTube.
Dependência nova exige justificativa no plano.

## VI. Operação
As invariantes de `origins.md` valem por referência: API oficial apenas, snapshot, `OrderLedger`,
SHA-256, claim atômico, readback e rollback. Sem automação de navegador. Seis ledgers. vidIQ só por ordem.

## VII. Segurança (fixo)
Segredos nunca em código, log ou commit; SecretProvider/keyring.

## VIII. Custo (fixo)
IA dentro dos tetos diários configurados (texto US$ 0,10/dia; imagem com teste de cota e no máximo 3 tentativas por família).

## IX. Simplicidade (fixo)
A solução mais simples que cumpre a spec vence; exceções registradas no plano.

## Governança
Alteração por edição justificada com incremento de versão.
