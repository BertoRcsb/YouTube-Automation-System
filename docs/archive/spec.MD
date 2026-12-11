# Especificação Técnica do Diretório

## 1. Propósito do sistema

O **YouTube Automation System** é uma plataforma para operar o ciclo completo de vídeos de um canal de jogos no YouTube.  
Ele organiza desde sincronização e análise até otimização de metadados e publicação, com controle de segurança e aprovação humana antes de escrita remota.

Em termos práticos, este diretório concentra:
- API e CLI para operação
- regras de negócio separadas por camadas
- integrações externas (YouTube, banco, fila, segredos)
- execução assíncrona de tarefas
- documentação técnica e operacional

## 2. Para que serve

O projeto foi desenhado para:
- sincronizar vídeos reais do canal
- analisar conteúdo e preparar decisões editoriais
- gerar proposta de otimização de metadados
- persistir mudanças em **changesets** auditáveis
- exigir aprovação antes de publicação
- aplicar e verificar atualização remota com validações de consistência

## 3. Como funciona (visão simples)

O sistema segue **Clean Architecture**, com responsabilidades separadas:

- **Domain (`src/domain`)**: regras de negócio puras, sem dependência de framework.
- **Application (`src/application`)**: casos de uso e orquestração.
- **Infrastructure (`src/infrastructure`)**: banco, YouTube API, segredos, fila.
- **Interfaces (`src/interfaces`)**: pontos de entrada (CLI e API).

Fluxo de dependência: o externo depende do interno, preservando testabilidade e manutenção.

## 4. Estrutura principal do diretório

- `src/`: código-fonte principal
- `apps/`: pontos de entrada de execução (quando aplicável)
- `workers/`: execução assíncrona
- `config/`: configurações e prompts
- `storage/`: artefatos locais (inclui snapshots/changesets)
- `tests/`: testes unitários, integração e API
- `docs/`: documentação técnica complementar
- `Makefile`: comandos operacionais padronizados

## 5. Como acionar o sistema

### 5.1 Pré-requisitos

- Python 3.13+
- Docker e Docker Compose
- FFmpeg e FFprobe
- credenciais OAuth do YouTube (para operações reais)

### 5.2 Inicialização

1. Instalar dependências:
   ```bash
   make setup
   ```
2. Subir serviços (API, PostgreSQL, Redis, worker):
   ```bash
   make dev
   ```
3. Autenticar com YouTube:
   ```bash
   make oauth
   ```
4. Verificar saúde do ambiente:
   ```bash
   make health
   ```

### 5.3 Operação diária (passo a passo)

1. Sincronizar vídeos do canal:
   ```bash
   make sync
   ```
2. Listar/inspecionar vídeo alvo:
   ```bash
   make videos
   make inspect-video VIDEO_ID=<id>
   ```
3. Gerar proposta de otimização sem escrita remota:
   ```bash
   make optimize-max VIDEO_ID=<id> DRY_RUN=true
   ```
4. Revisar changeset gerado em `storage/changesets`.
5. Aprovar alterações:
   ```bash
   make approve VIDEO_ID=<id>
   ```
6. Publicar metadados aprovados:
   ```bash
   make publish VIDEO_ID=<id>
   ```

Observação: o fluxo foi implementado com proteção para evitar escrita não aprovada e para verificar divergência de estado remoto antes/depois da aplicação.

## 6. Segurança e controle de mudança

O sistema adota controles explícitos:
- uso de provedor de segredos (sem credenciais hardcoded)
- geração de snapshot de estado remoto antes da alteração
- criação de changeset com estado (`READY_FOR_REVIEW`, `APPROVED`, `APPLYING`, `APPLIED`, `VERIFIED`, `FAILED`)
- validação de escopo OAuth para escrita
- verificação de consistência remota antes e após publicar
- material de rollback preservado no changeset

## 7. Modo SDD (Specification-Driven Development)

Este diretório deve evoluir com base em especificações versionadas, não por mudanças ad hoc.

### 7.1 Ciclo SDD recomendado

1. **Especificar**: objetivo, entradas, saídas, regras, estados e critérios de aceite.
2. **Projetar**: mapear impacto por camada (Domain, Application, Infrastructure, Interfaces).
3. **Implementar**: aplicar mudanças pequenas e rastreáveis.
4. **Validar**: testes e verificações compatíveis com o escopo.
5. **Documentar**: atualizar documentação técnica e operacional.
6. **Operar e medir**: coletar evidências para a próxima iteração.

### 7.2 Contrato mínimo para novas features

Cada evolução deve registrar:
- problema de negócio
- decisão técnica
- comandos de execução
- estados do fluxo e transições
- riscos e rollback
- evidências de validação

## 8. Como este `spec.MD` deve evoluir

Sempre que houver mudança relevante (novo comando, novo estado de changeset, nova integração, alteração de fluxo), atualizar:

1. seção de propósito/escopo, se a responsabilidade do sistema mudar
2. passo a passo operacional, se o uso em produção mudar
3. seção SDD, se o padrão de evolução for ajustado
4. referências para docs mais detalhadas em `docs/`

Regra prática: se a operação mudou, este arquivo precisa mudar no mesmo ciclo.

## 9. Referências internas recomendadas

- `README.md`
- `docs/ARCHITECTURE.md`
- `docs/COMPLETE_WORKFLOW.md`
- `docs/DEVELOPMENT.md`
- `src/interfaces/cli/main.py`
- `src/interfaces/api/main.py`
- `Makefile`
