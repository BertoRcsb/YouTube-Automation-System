# Contrato canônico do YouTube Automation System

Este documento define o comportamento obrigatório do projeto. Ao iniciar uma
sessão, agentes e pessoas desenvolvedoras devem ler, nesta ordem:

1. `origins.md`;
2. `README.md`;
3. o código relacionado à tarefa.

Para operações reais no canal, leia também `docs/AGENTS_NOTES.md`, confira
`storage/working/channel_audit/apply_progress.json` e siga o skill
`.skills/youtube-max-optimizer/SKILL.md`.

## Autoridade e precedência

Em caso de conflito, use esta precedência, da maior para a menor autoridade:

1. regras da plataforma, instruções do sistema e requisitos de segurança;
2. ordem atual e explícita do proprietário;
3. este `origins.md`;
4. `README.md`;
5. defaults e comportamento herdado do código.

Uma ordem nova do proprietário pode substituir escolhas anteriores do projeto,
mas não pode desativar limites da plataforma, controles de acesso, proteção de
segredos ou verificações necessárias para impedir escrita no canal errado. O
sistema executa somente o que foi pedido e não amplia silenciosamente o escopo.

## Fluxo oficial

```mermaid
flowchart LR
    A[prepara a live] --> B[Pesquisa própria]
    B --> C[Pesquisa brasileira]
    C --> D[Pesquisa internacional]
    D --> E[Metadata e thumbnail]
    E --> F[READY_FOR_REVIEW]
    F --> G[Captura e análise local]
    G --> H{Ordem explícita}
    H -->|live ativa| I[Aplicar pacote na live]
    H -->|barra S| J[Analisar últimos 5 minutos]
    J --> K[Short ou vídeo candidato]
    K --> L[READY_FOR_REVIEW]
    L -->|publicar| M[Staging privado]
    M --> N[Configurar Studio]
    N --> O[Readback remoto]
    O --> P[VERIFIED]
    P --> Q[Consolidar aprendizado]
    Q -->|sucesso reconhecido| R[Limpar somente a sessão]
```

`prepara a live` pesquisa, cria e persiste um pacote revisável, mas não escreve
no YouTube. A captura e a análise podem começar localmente quando a live for
detectada. Nenhuma transição remota presume autorização a partir de uma etapa
local bem-sucedida.

## Comandos canônicos

| Ordem natural | Interface determinística | Efeito autorizado |
|---|---|---|
| `prepara a live` | `make prepare-live` | Pesquisa, gera metadata e thumbnail, persiste o pacote e inicia monitoramento local; zero escrita remota. |
| `live ativa` | `make live-active` | Aplica somente o pacote preparado na única live válida do canal autorizado e exige readback. |
| `status` | `make live-status` | Exibe sessão, captura, candidatos e bloqueios sem mudar estado. |
| `\S` | comando do console da sessão | Analisa exatamente `[agora - 300s, agora]` e cria candidatos factuais. |
| `publicar` | `make publish-session` | Publica somente os itens `READY_FOR_REVIEW` da sessão atual, começando em staging privado e terminando com readback. |
| confirmação de sucesso ou `pode apagar` | `make acknowledge-success` | Autoriza limpeza depois de verificação e consolidação dos dados permanentes. |

Os comandos determinísticos aceitam `SESSION_ID`. Sem esse identificador, só
podem usar a única sessão ativa; qualquer ambiguidade bloqueia a operação.

## Invariantes

### Evidência e pesquisa

- Cada preparação combina histórico próprio com referências brasileiras e
  internacionais atuais, separando live, vídeo e Short por idade de publicação.
- Dados ausentes continuam ausentes; nunca são convertidos em zero nem
  inventados. Métricas privadas de concorrentes não são inferidas.
- A adaptação entre PvP e PvE pode aproveitar linguagem e necessidades do
  público, mas nunca promete um modo que o conteúdo não entrega.
- vidIQ é complementar, estritamente opt-in por ordem atual do proprietário e
  nunca bloqueia a esteira quando estiver ausente ou sem crédito.
- Títulos, descrições, tags, thumbnails e cortes devem ser rastreáveis às
  evidências do conteúdo ou da pesquisa.

### Pacotes, identidade e qualidade

- O mesmo `session_id`, `package_id` e hash acompanha pesquisa, pacote, mídia,
  publicação, aprendizado e limpeza.
- Um pacote de live segue `PREPARED -> READY_FOR_REVIEW -> CLAIMED -> APPLIED
  -> VERIFIED`; sucesso remoto exige leitura de volta.
- Thumbnails usam um dos templates aprovados, logos oficiais sem deformação e
  composição determinística de texto. IA pode gerar personagem, veículo ou
  cenário, mas não texto ou logos.
- Gameplay não recebe super-resolution, preenchimento generativo ou ampliação
  acima de `1.0`. Resolução e FPS declarados nunca excedem a fonte real.
- Captura, análise, console e health check são independentes; uma falha de
  análise não pode interromper a captura recuperável.

### Escrita remota e publicação

- `prepara a live`, `status` e `\S` nunca autorizam escrita remota.
- Somente a ordem explícita `live ativa` autoriza aplicar o pacote exato à live;
  somente `publicar` autoriza os itens preparados da sessão atual.
- A autorização nunca é construída pelo mesmo comando que escreve. `live-session
  order` é o único ponto que registra uma ordem do proprietário (`OrderLedger`),
  amarrada ao canal da sessão e ao SHA-256 do pacote revisado; `apply`/`publish`
  só recebem `--order-id` e o gateway revalida canal, operação, validade e
  não-consumo contra esse registro a cada escrita. Limite honesto: isto é um
  JSON local append-only, não uma assinatura criptográfica — qualquer processo
  com acesso ao disco desta máquina poderia chamar `OrderLedger.register()`
  diretamente, assim como a CLI legítima faz. O que isso fecha é a forma
  específica de autoaprovação já observada (uma função fabricando, no mesmo
  corpo, a ordem e a autorização para a própria escrita que está prestes a
  fazer), não uma garantia contra código local hostil.
- Antes de qualquer alteração, o sistema valida canal, destino, sessão e hash e
  cria snapshot completo. Campos não alterados, inclusive
  `defaultAudioLanguage`, são preservados.
- Toda escrita é idempotente, possui claim atômico, rollback quando aplicável e
  readback. Erro, quota esgotada, seletor divergente ou resposta parcial nunca é
  registrado como sucesso.
- Uploads começam privados. Promoção a público ocorre somente após processamento
  e configuração do Studio verificados.

### Aprendizado e limpeza

- Permanecem exatamente seis ledgers: `channel_performance.json`,
  `market_benchmarks.json`, `seo_packaging.json`, `live_performance.json`,
  `video_performance.json` e `shorts_performance.json`.
- Resultados são comparados apenas entre formatos equivalentes e na mesma idade
  de publicação. Estratégias só substituem a base quando melhoram pelo menos
  10% sem piora crítica superior a 5%.
- A autorização de limpeza pode ser registrada antes do término, mas só executa
  após `VERIFIED` e consolidação dos seis ledgers.
- A limpeza alcança apenas temporários com ownership comprovado da sessão.
  Credenciais, referências visuais, fontes, logos, ledgers, snapshots e outros
  runs são preservados.

## Gate para operações reais

Antes de otimizar ou escrever em um vídeo real, analise o conteúdo real, use
dados disponíveis do YouTube e do histórico do canal, persista um changeset e
produza um relatório `READY_FOR_REVIEW`. Nenhum teste ou golden flow local faz
write real. Uma escrita remota exige a ordem explícita correspondente e termina
somente após readback verificável.
