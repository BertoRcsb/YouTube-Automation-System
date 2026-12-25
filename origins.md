# Contrato canônico do YouTube Automation System

> **Decisão editorial (specs 033/034):** para o canal de referência, preserve a live original, no máximo um Short por dia (zero se faltar qualidade), um compilado semanal OU duas partes não sobrepostas quando houver qualidade suficiente; 1–2 Reels/dia no Instagram, máximo 2; gameplay gravada recebe SEO próprio. Cérebro e Hermes obrigatórios no preparo, com aprendizado registrado. Guardas e rotinas implementadas e testadas localmente; revisão humana integral, inventário e gates remotos ainda precisam ser comprovados. Use apenas `daily 'live finalizada' --no-publish` quando o dono der a ordem; não execute a variante que agenda/publica automaticamente enquanto esses gates não forem verificados. Preserve a máxima qualidade nativa sem upscale e aprovações humanas separadas de upload privado e publicação. Leia a [metodologia pública](specs/034-filtro-narrativo-shorts/public-methodology.md). Outros perfis permanecem como estavam.

Este documento define o comportamento obrigatório do projeto. Ao iniciar uma
sessão, agentes e pessoas desenvolvedoras devem ler, nesta ordem:

1. `origins.md`;
2. `README.md`;
3. o código relacionado à tarefa.

Para otimizar vídeos reais, siga o skill `.skills/youtube-max-optimizer/SKILL.md`.
No canal de referência, leia também `docs/AGENTS_NOTES.md`. A auditoria de
2026-10-30 (`storage/working/channel_audit/`) não existe mais; o estado atual
das capas está em `storage/channel_inventory/covers.json` e o das mudanças
aplicadas, nos experimentos de `storage/learning/seo_packaging.json` (spec 017).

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
    A[preparar a live] --> B[Pesquisa própria e de mercado]
    A --> E[Quatro famílias de thumbnail]
    B --> F[Pacote e READY_FOR_REVIEW automático]
    F -->|live ativa| I[Aplicar pacote na live]
    I -->|live finalizou| G[Selecionar melhor fonte própria e resumir pesquisa]
    G -->|preparar formato| K[Short, corte ou gameplay local]
    K --> L[READY_FOR_REVIEW automático]
    L -->|publicar| M[Staging privado]
    M --> N[Aplicar metadados pela API]
    N --> O[Readback pela API]
    O --> P[VERIFIED]
    P --> S[Tarefas pendentes no Studio manual]
    P --> Q[Consolidar aprendizado]
    Q -->|primeiro lote bem-sucedido| R[Limpar temporários da sessão]
```

Cada sessão diária usa `America/Sao_Paulo` e Python 3.14 em `.venv`. O estado,
os pacotes, a pesquisa e os artefatos mantêm os mesmos `session_id`,
`package_id` e IDs de candidato/evidência ao longo do fluxo. Mapa, servidor,
reset e objetivo devem vir de contexto confirmado.

### Perfil do canal (spec 016)

Quem é o canal fica fora do código, em `config/channel.yaml` (local, criado por
`configurar`; modelo `config/channel.example.yaml`): nome, comunidade,
apresentador, ID do canal, plataforma (PC, PS5, PS4, Xbox), jogo padrão,
formatos do pós-live e modo da capa. O ID do canal das travas de escrita vem de
`YOUTUBE_EXPECTED_CHANNEL_ID` ou do perfil; sem nenhum dos dois, as ordens
recusam e mandam rodar `configurar`, nunca caem em outro canal. Os perfis de jogo
de `config/knowledge/series_templates.yaml` são genéricos, com marcadores
preenchidos pelo perfil, que pode substituí-los chave a chave em `series`.

O **canal de referência** é o Berto RCSB Plays | J4CKASS
(`config/channels/berto-rcsb-plays.yaml`): Arma Reforger no PS5, só Shorts no
pós-live e capa gerada por IA. Ele promove amizade, jogos e cultura nerd em
PT-BR, sem pauta política, religiosa ou provocação gratuita. As ordens do dono
citadas abaixo (specs 004 a 014) valem para esse canal; para os demais, o
padrão do sistema é o do perfil.

`configurar` (e seus passos `perfil`, `google`, `login`, `instagram`) só escreve
arquivos locais e o cofre de segredos; `login` lê o canal autenticado
(`channels.list mine`) e não escreve no YouTube. Instagram é opcional: sem ele,
o fluxo do YouTube roda inteiro e as redes ficam só como arquivos locais.

## Comandos canônicos

Execute as ordens por `python -m src.interfaces.cli.main daily '<ordem>'`.

| Ordem natural | Interface determinística | Efeito autorizado |
|---|---|---|
| `configurar` | `configurar [perfil|google|login|instagram]` | Configuração inicial (spec 016): perfil do canal, cliente OAuth, login com escopos de publicação e Analytics e detecção do canal. Só local e leitura no YouTube. |
| `preparar a live [sobre <jogo>]` | `daily 'preparar a live' [--cenario <texto>]` | Abre ou retoma a sessão sem exigir ID de live, coleta pesquisa e prepara o pacote local mais prompts para as quatro famílias visuais. Pesquisa incompleta é avisada em destaque, com a mensagem do erro. Pelo modo da capa do perfil: `ia_automatica` tenta gerar a imagem; `prompt_epico` e `imagem_propria` imprimem em destaque o prompt para colar no ChatGPT/Gemini (o segundo usa a imagem do dono como base); `fixa` anexa a capa fixa do perfil. |
| `preparar live de hoje` | `daily 'preparar live de hoje'` | Arma a observação, não inicia relógio global nem escreve remotamente. |
| `live iniciada` | `daily 'live iniciada' --live-id '<ID>'` | Vincula início real confirmado; ID opcional somente quando identificação única e confirmada. |
| `ultimos 5 minutos bons para short` | `daily 'ultimos 5 minutos bons para short'` | Marcador local com instante original, janela relativa ao início real; sem autorização de publicar. |
| `ultimos 10 minutos bons para corte` | `daily 'ultimos 10 minutos bons para corte'` | Marcador local. |
| `ultimos 12 minutos bons para gameplay` | `daily 'ultimos 12 minutos bons para gameplay'` | Marcador local. |
| `o cenário de hoje é <texto>` | `daily 'o cenário de hoje é <texto>'` | Registra o cenário confirmado da live; ele vira fato na descrição e diferencial do título. Não escreve no canal. |
| `live ativa` | `daily 'live ativa'` | Aplica o pacote preparado à única live válida do canal autorizado e exige readback. Quando falta arte válida, usa a capa atual. |
| `live finalizada` (também `live finalizou`) | `daily 'live finalizada' --no-publish [--so-encerrar] [--trecho HH:MM:SS-HH:MM:SS ...]` | Encerra a sessão e prepara localmente os derivados conforme perfil, sem publicar nem agendar enquanto os gates remotos estiverem pendentes. No perfil de referência só Shorts, máximo 1 por dia BRT, zero se não houver qualidade. Preferir 7–25s, até 60s com arco comprovado; marcações do dono priorizam triagem sem dispensar revisão. Lives originais preservadas. |
| `iniciar` | `daily 'iniciar' [--so-checar]` | Mesma ordem e mesmas travas de `live ativa`, precedida de uma conferência local (sessão aberta e de hoje, pacote da live, capa válida, disco livre, leitor de cenas, IA de texto). Bloqueio da conferência: não ativa e não escreve. `--so-checar` só confere. |
| `finalizar` | `daily 'finalizar' [--no-publish] [--so-encerrar] [--trecho ...]` | Mesma ordem e mesmas travas de `live finalizada`, escolhendo a sessão recuperável mais recente (nunca uma sessão com mais de 3 dias sem `--session-id`) e gravando `resumo.md` na pasta da sessão. |
| `preparar os shorts`, `preparar os cortes`, `preparar a gameplay` | `daily '<ordem>'` | Analisa e renderiza somente os formatos pedidos. Shorts do perfil de referência em 9:16, preferencialmente 7–25 segundos, até 60 com narrativa, cortes de 4 a 15 minutos e gameplay de 20 a 35 minutos (a seleção automática de gameplay continua mirando 20 a 25). Na gameplay escolhida pelo dono (`--gameplay <trechos>`), `--abertura HH:MM:SS-HH:MM:SS` põe de 8 a 15 segundos no início, pode repetir um momento do arco e vira o capítulo `00:00 Abertura`; vale para uma única `--gameplay` e a soma não passa de 2100 s (35 min). |
| `preparar lote nas redes` | `daily 'preparar lote nas redes' [--quantidade N]` | Só local e leitura: ranqueia os melhores Shorts públicos do canal por views, baixa os próprios e grava registro e rascunho de revisão para o lote de Reels. Não escreve em rede social. |
| `publicar lote nas redes` | `daily 'publicar lote nas redes' --social-review <arquivo>` | Ordem do dono: agenda os Reels revisados no Instagram, nos horários de `social_backfill.times`, com mídia, hash e leitura de volta do link. |
| `medir o canal` | `daily 'medir o canal'` | Lê o YouTube Analytics e grava, por vídeo público, as métricas com 2, 7 e 28 dias nos seis ledgers; imprime o placar da semana. Só leitura: não escreve no canal e não roda dentro de `preparar a live`. |
| `preparar o canal` | `daily 'preparar o canal'` | Lê o canal pela API (só leitura) e grava o pacote local `channel_branding` com palavras-chave, descrição e idioma padrão de `config/knowledge/channel_profile.yaml`, mostrando antes, depois e diferença. Não escreve no canal. |
| `aplicar o canal` | `daily 'aplicar o canal'` | Ordem do dono para aplicar o pacote preparado: registra a ordem no `OrderLedger` (SHA-256 do pacote), grava snapshot completo do `brandingSettings`, escreve só palavras-chave, descrição e idioma padrão pelo `PublicationGateway`, confere cada campo por readback e restaura o snapshot se divergir. Recusa se o canal mudou desde a preparação. País, trailer, banner e seções ficam fora. |
| `preparar a gameplay gigante` | `daily 'preparar a gameplay gigante' --partes <sessão>,<sessão> [--alvo-min 20-75] [--foco intensidade|combate] [--reabrir]` | Rascunho local com trechos em ordem e fontes rastreáveis. Para compilação semanal do perfil de referência aplicar modo único OU dividido, janelas exclusivas, reserva idempotente, revisão de fontes completas; fonte faltante não autoriza declarar semana completa. Não escreve no canal. |
| `usar o vidIQ para otimização máxima` | `daily 'usar o vidIQ para otimização máxima'` | Consulta vidIQ para a sessão selecionada quando disponível e dentro do orçamento autorizado. |
| `anexar thumbnail` | `daily 'anexar thumbnail' --thumbnail <arquivo>` | Valida a imagem devolvida pelo proprietário e associa a versão válida à live ou ao candidato exato. Sem atestação externa, uma imagem fora do padrão (proporção, WebP, mais de 2 MB) é recortada ao centro para 1280×720 (1080×1920 no Short) em JPEG antes da validação; imagem já válida não muda. |
| `otimizar o vídeo <id ou link>` | `daily 'otimizar o vídeo <id|link>' [--game <jogo>] [--source <arquivo>]` | Para vídeo próprio privado, não listado ou público: analisa o conteúdo real (fonte local ou download do próprio vídeo), pesquisa e prepara título, descrição com capítulos e tags; aplica metadados e uma thumbnail nova no padrão das referências pela API, com snapshot, `OrderLedger`, readback e rollback dos metadados. Nunca altera a visibilidade. Se a arte não for gerada, mantém a capa atual e entrega o prompt; se a API recusar a capa, os metadados verificados permanecem e a recusa é relatada. Exige evidência do conteúdo; sem ela, nada é escrito. |
| `auditar as capas` | `daily 'auditar as capas'` | Spec 017. Só leitura: lista os vídeos do canal, baixa a capa oficial de cada um, classifica o estilo e grava `storage/channel_inventory/covers.json`. |
| `preparar capas [--quantidade N]` | `daily 'preparar capas'` | Spec 017. Local: gera a capa nova no padrão atual (provider `codex` primeiro) para os vídeos fora do padrão, guarda a capa antiga baixada e deixa pacotes `READY_FOR_REVIEW` só de capa. |
| `receber capas` | `daily 'receber capas'` | Spec 017. Local: pega as imagens que o dono salvou em `storage/cover_inbox/<vídeo>/` (geradas de graça no app do Gemini a partir do `prompt.md` da pasta), refina os detalhes pelo Codex com trava de estrutura e monta os pacotes de capa. Não gera imagem nova nem escreve no canal. |
| `aplicar capas` | `daily 'aplicar capas'` | Spec 017. Ordem do dono: aplica só os pacotes de capa preparados, com `OrderLedger`, snapshot, readback e desfazer. Não muda metadados nem visibilidade. |
| `melhorar o canal [--sombra]` | `daily 'melhorar o canal'` | Spec 017. Rotina diária: mede, pesquisa, ranqueia, prepara e, dentro da ordem permanente, aplica. Com `--sombra` só prepara e relata. |
| `estudar o mercado` | `daily 'estudar o mercado'` | Specs 017/018. Só leitura, para cada jogo do canal (Arma Reforger e Gran Turismo 7): pesquisa pública, os últimos 50 vídeos dos canais de `storage/market/channels.json` com outlier = views ÷ mediana do próprio canal (≥ 2×), perfil das capas e padrões **candidatos** (só viram base com 3 experimentos vencedores). vidIQ só com `VIDIQ_CREDITS=1`, cobrado por tool no `CreditLedger` (70/dia, 2.000/mês). Grava `storage/market/`. Também roda dentro de `melhorar o canal`. |
| `medir alcance` | `daily 'medir alcance'` | Spec 018. Só leitura do canal: cria uma vez o job `channel_reach_basic_a1` da YouTube Reporting API e grava impressões e CTR por vídeo e dia em `channel_performance` (chaves `reach:<vídeo>:*`; continuam exatamente seis ledgers). API desativada no projeto do Google → mostra o link para ativar, sem erro. |
| `diagnosticar ia` | `daily 'diagnosticar ia'` | Spec 018. Só leitura: manda uma frase curta ("Responda apenas OK.") a cada IA de texto de `AI_TEXT_PROVIDERS` (OK, FALHOU, SEM_CHAVE ou FORA_DO_AR, com o motivo mascarado, 90 s de limite) e checa se as de imagem estão disponíveis, sem gerar imagem. Grava `storage/improvement/health/AAAA-MM-DD-ia.json`. O Hermes roda isso todo dia às 8h30 (`canal-saude`). |
| `estudar o vidiq` | `daily 'estudar o vidiq'` (com `VIDIQ_CREDITS=1`) | Spec 018. A parte paga do estudo, só leitura no canal: `vidiq_title_thumbnail_wins`, `vidiq_score_thumbnail` nas capas do estilo do estudo, `vidiq_outliers`, `vidiq_trending_videos`, `vidiq_keyword_research` e a busca de outliers de Reels (`vidiq_instagram_tiktok_outlier_search`). 22 chamadas de 5 créditos; teto de 300 no estudo e de 70 por dia no `CreditLedger`; cache de 24 h. Sem saldo, o status é `SEM_SALDO` e nada é gasto. O Hermes roda isso na segunda e na terça depois da renovação do plano (`vidiq-pos-renovacao`). |
| `variar texto` | `daily 'variar texto' --evento <tipo> --tipo titulo_short\|capa\|legenda_reel --descricao '<trecho>'` | Spec 018. Só leitura: 5 variações de texto pela cadeia de IA de texto (`natural_text.short_variants`), recusadas as que parecem rótulo de evento (`check_natural`); sem IA, usa o banco de frases neutras. Nunca grava nada; o dono confere com o trecho. |
| `desfazer capa <id ou link>` | `daily 'desfazer capa <id>'` | Spec 018. Reenvia a capa antiga guardada (`storage/cover_packages/<id>/previous-cover.jpg`) com ordem no `OrderLedger`, snapshot e readback; não abre experimento. Só com a frase do dono na mensagem atual. |
| `preparar otimização do vídeo <id>` / `aplicar otimização do vídeo <id>` | `daily 'preparar otimização do vídeo <id>'` / `daily 'aplicar otimização do vídeo <id>'` | Spec 017. `otimizar o vídeo` em duas etapas: preparar é local e grava `storage/optimizations/<id>/latest.json` com o SHA-256 do pacote; aplicar confere o hash (pacote mudou → recusa) e escreve com as mesmas travas de `otimizar o vídeo`. Aplicar só com a frase do dono na mensagem atual. |
| `autorizar melhoria contínua` / `pausar melhoria contínua` | `daily '<ordem>'` | Spec 017. Só o dono: grava ou desliga a ordem permanente (limites e validade). Gravar exige terminal interativo ou `--confirmo-limites`, depois de os limites serem mostrados ao dono. |
| `status` | `daily status` | Exibe sessão, fontes, candidatos e bloqueios sem mudar estado. |
| `\S` | comando do console da sessão | Analisa exatamente `[agora - 300s, agora]` e cria candidatos factuais. |
| `publicar` | `daily publicar` | Publica os candidatos elegíveis já preparados, com staging privado, readback e capa padrão se faltar arte válida. |
| confirmação de sucesso ou `pode apagar` | `make acknowledge-success` | Comando de limpeza do fluxo legado, após verificação e consolidação. Não é gate intermediário do fluxo diário. |

A CLI diária aceita `--session-id` quando houver mais de uma sessão elegível.
Os comandos técnicos existentes continuam disponíveis para os fluxos legados.
O fluxo diário não pede confirmações intermediárias entre preparação, análise
e render local. `READY_FOR_REVIEW` é produzido automaticamente; escrita remota
continua condicionada à ordem autorizadora exata descrita abaixo.

## Invariantes

### Evidência e pesquisa

- Cada preparação combina histórico próprio com referências brasileiras e
  internacionais atuais, separando live, vídeo e Short por idade de publicação.
- A pesquisa registra `search_region` (geografia da consulta) separada de
  `channel_country` (país declarado pelo canal); região de busca nunca é usada
  como prova de localização do canal. Evidências, cobertura e falhas ficam
  associadas aos IDs da sessão.
- Cada pesquisa de live exige dez canais brasileiros e dez internacionais distintos.
  Cobertura insuficiente fica registrada e permite que os trabalhos independentes continuem.
- Dados ausentes continuam ausentes; nunca são convertidos em zero nem
  inventados. Métricas privadas de concorrentes não são inferidas.
- A adaptação entre PvP e PvE pode aproveitar linguagem e necessidades do
  público, mas nunca promete um modo que o conteúdo não entrega.
- vidIQ é complementar, estritamente opt-in por ordem atual do proprietário e
  nunca bloqueia a esteira quando estiver ausente ou sem crédito.
- Títulos, descrições, tags, thumbnails e cortes devem ser rastreáveis às
  evidências do conteúdo ou da pesquisa.
- Por ordem do dono de 2026-12-05 (spec 006), a lista fixa `tags_market` do
  perfil do jogo (`config/knowledge/series_templates.yaml`), medida na pesquisa
  pública do nicho, entra nas tags da live e dos derivados sem depender de
  evidência no conteúdo, e as hashtags de alcance de jogos vizinhos (`#arma3`,
  `#squad`, `#arma4`) entram na descrição da live. Títulos e descrições continuam
  sem afirmar o que o conteúdo não entrega. Títulos de cortes e gameplay saem como
  `<gancho> | <jogo>`; os de Shorts terminam com as hashtags do nicho. Cada
  derivado registra em `title_niche_check` o que falta para o padrão dos líderes;
  é aviso para a revisão editorial e não bloqueia.
- Por ordem do dono de 2026-12-19 (spec 021), toda descrição publicada (vídeo, Short, corte,
  gameplay, live e otimização) leva, bem visível logo depois do 1º parágrafo, o site
  `https://j4ckass.pages.dev/` e o Instagram `https://www.instagram.com/gameplay_do_berto`,
  pelo bloco único de `src/application/services/channel_links.py` (idempotente, dentro de 5.000
  bytes). Nos vídeos já publicados, `daily 'preparar otimização do vídeo <id>' --so-links` muda
  só a descrição, e `aplicar otimização do vídeo` segue com ordem, snapshot e readback.
- Na preparação de cada live, use os detalhes editoriais da sessão para chegar
  o mais perto possível de 5.000 bytes na descrição. Apresente o jogo e o
  contexto confirmado logo na abertura, incorpore os termos de busca na
  redação e inclua chamadas para o chat e a inscrição. Use hashtags relevantes
  em minúsculas. Aproveite também o campo separado de 500 caracteres de tags
  com termos pertinentes. Prefira referências próprias e parágrafos completos
  quando o espaço restante for pequeno.

### Pacotes, identidade e qualidade

- O mesmo `session_id`, `package_id` e hash acompanha pesquisa, pacote, mídia,
  publicação, aprendizado e limpeza.
- Um pacote de live segue `PREPARED -> READY_FOR_REVIEW -> CLAIMED -> APPLIED
  -> VERIFIED`; sucesso remoto exige leitura de volta.
- O fluxo mantém quatro famílias de thumbnail: live, Short, cortes e gameplay.
  Para Arma Reforger, deriva em conjunto das duas referências aprovadas
  `arma_reforger_anizay_incendio.png` e
  `arma_reforger_operador_tempestade_poeira.png`, identificadas por hash; são
  referências de composição, não fatos da sessão. IA pode gerar personagem,
  veículo ou cenário, mas não texto ou logos. Logos oficiais sem deformação e
  texto determinístico são aplicados na composição final. Exceção, por ordem do
  dono de 2026-12-04 (spec 004): na capa da **live**, a IA desenha cena,
  texto e logos PS5 e ARMA REFORGER dentro da imagem, com prompt escrito por
  dia; a atestação marca `text_by_ai=true` e `official_logos_verified=false`
  até o dono conferir. Por ordem do dono de 2026-12-09 (spec 014), o prompt
  segue a gramática das capas aprovadas em
  `assets/thumbnail_references/approved/` (barra de marca pequena no topo,
  assinatura pequena no rodapé, texto em três níveis só em branco ou na cor do
  material, cena em três camadas com uma história, layout e tipografia em
  rodízio) e o universo do canal em `config/knowledge/thumbnail_universe.yaml`
  (escala de guerra total, inimigo genérico sem insígnias, operador e
  armamento padrão do grupo, cenário confirmado da live). A capa atual da live
  é mantida se não houver arte válida. Cortes e gameplay sem arte válida ficam
  privados e sem agendamento até `anexar thumbnail`; Shorts não dependem de capa.
  Cada derivado recebe a capa verificada da live de origem com o selo SHORT,
  CORTE ou GAMEPLAY no lugar do selo da live. Uma recusa da capa de Short
  vira tarefa manual do Studio. A composição da live segue o
  gabarito `config/knowledge/thumbnail_layout.yaml`, medido nas duas referências;
  os logos oficiais vêm de `assets/branding/logo_ps5.png` e
  `logo_arma_reforger.png` e, sem eles, a arte sai com
  `official_logos_verified=false`.
  A arte diária é gerada por IA com variação diária e checagem de novidade contra
  as últimas cinco capas; se a geração falhar, o prompt exato é entregue ao proprietário.
  O bioma do prompt (inverno, Oriente Médio, deserto ou mata) vem do mapa e do
  cenário confirmados e escolhe camuflagem, ambiente e inimigo; a linha de marca
  segue a plataforma do perfil (PC sem logo PlayStation) (spec 016).
- A fonte de vídeo do fluxo diário é gravação própria, exportação local
  autorizada ou, por ordem do proprietário, o VOD da própria live do canal
  autorizado (`channel_id` verificado antes do download). Por ordem do dono de
  25/12/2026, a aquisição e entrega nunca aceitam resolução inferior a 1080p
  nativos (1920×1080 paisagem ou 1080×1920 vertical); priorizar maior formato
  e FPS disponíveis, sem upscale. Selecionar vídeo/áudio separados quando
  disponíveis e muxar sem recodificar. Verificar dimensões, áudio, duração e
  decodificação; bloquear abaixo do mínimo ou acesso negado; Google Takeout
  oficial é a alternativa. Não importar cookies exportados nem contornar 403.
  Lives originais permanecem intactas.
  `DAILY_RECORDINGS_ROOT` pode ser uma pasta por sessão ou a pasta comum onde o
  OBS grava; nesta, só contam arquivos gravados depois da preparação da sessão.
  Não buscar nem importar gravações de terceiros, de outras pastas ou serviços.
- Gameplay não recebe super-resolution, preenchimento generativo ou ampliação
  acima de `1.0`. Resolução e FPS declarados nunca excedem a fonte real.
- Captura, análise, console e health check são independentes; uma falha de
  análise não pode interromper a captura recuperável.

### Escrita remota e publicação

- `prepara a live`, `status` e `\S` nunca autorizam escrita remota.
- Somente a ordem explícita `live ativa` (ou `iniciar`, com conferência prévia) autoriza aplicar o pacote exato à live;
  publicação exige autorização exata dos itens preparados, revisão integral e gates verificados.
  Enquanto inventário e gates remotos estiverem pendentes, `live finalizada` e `finalizar`
  são apenas locais com `--no-publish`. O registro de ordem não substitui revisão humana.
- `READY_FOR_REVIEW` é um comprovante técnico gerado automaticamente. Na interface
  diária, a ordem explícita `live ativa` ou `publicar` registra a autorização no
  `OrderLedger` antes de chamar o executor. O executor recebe o ID da ordem e
  revalida canal, alvo, operação, validade e SHA-256 do pacote a cada escrita.
  O registro local pressupõe acesso ao disco controlado. Alterar o pacote exige
  uma ordem nova. A interface técnica mantém o registro `live-session order`.
- Antes de qualquer alteração, o sistema valida canal, destino, sessão e hash e
  cria snapshot completo. Campos não alterados, inclusive
  `defaultAudioLanguage`, são preservados.
- Toda escrita é idempotente, possui claim atômico, rollback quando aplicável e
  readback. Erro, quota esgotada, seletor divergente ou resposta parcial nunca é
  registrado como sucesso.
- Uploads começam privados. Promoção ocorre após processamento, confirmação de
  formato e operações obrigatórias verificadas pela API do YouTube. Operações
  suportadas pela API usam somente a API oficial, com snapshot e readback.
  Configurações e extras disponíveis apenas no YouTube Studio são manuais e
  aparecem como tarefas pendentes; não automatizar o navegador. Edição do
  original permanece fora do fluxo diário e segue o procedimento legado com
  alvo e intervalos explícitos.

### Cadência e marcadores (specs 033/034)

- Perfil de referência: no máximo um Short/dia BRT, zero se faltar qualidade,
  e 1–2 Reels/dia por conta (máximo 2), somente derivados validados, sem duplicar.
- Semana editorial domingo–sábado BRT: um compilado ou duas partes exclusivas
  domingo–quarta e quinta–sábado; dividir somente com qualidade suficiente em
  ambas. Reservar janela idempotente; não misturar modos nem sobrepor fontes.
  Meta 15–25 min ou menos conforme material útil. Gameplay independente recebe
  SEO próprio e mantém sua rotina. Não inventar sessões futuras.
- Marcadores preservam instante original, início real confirmado, janela limitada
  ao início e tipo; o relógio auxiliar reinicia, o global nunca. Shorts escaneiam
  janela primeiro apenas com identidade temporal, digest e cobertura comprovados;
  revisão pendente bloqueia, fallback integral apenas com janela verificada vazia.
  Cortes/gameplay priorizam marcadores no ranking após análise integral.
- A revisão integral de fonte/render, máxima qualidade nativa sem upscale e
  aprovação separada de upload privado/publicação permanecem obrigatórias.
  Guardas locais foram testadas; inventário e gates remotos ainda não comprovados.
- Um horário de publicação já passado nunca é reaproveitado: o item recebe o
  próximo horário livre, respeitando `max_per_day` do formato.
- Todo pacote novo de derivado declara o idioma do perfil do jogo (`pt-BR`) no
  texto e no áudio. A transcrição do fluxo diário usa esse mesmo idioma.
- O resultado de `publicar` lista em `tarefas_studio` o "Vídeo relacionado" de
  cada Short, apontando para o vídeo da semana público mais recente; a tarefa é
  feita à mão no Studio.

### Melhoria contínua (spec 017)

Por ordem do dono de 2026-12-11, o canal (YouTube e Instagram) tem um ciclo diário de
medir, pesquisar, ranquear, preparar, aplicar e aprender, operado por um time de agentes
(Hermes, Claude e Codex). Os agentes nunca chamam o YouTube nem o Instagram: só ordens da
CLI, e só a CLI escreve.

- **Ordem permanente.** Só vale depois de o dono rodar `autorizar melhoria contínua`, que
  grava escopo, limites e validade (30 dias, renovável) em `storage/authority/standing/`
  com SHA-256. `pausar melhoria contínua` desliga na hora. Cada escrita feita sob ela ainda
  registra uma ordem própria no `OrderLedger`, com snapshot, readback e rollback; a ordem
  permanente só dispensa a frase do dono a cada vez, nunca essas verificações.
- **Escopo permitido.** Título, descrição, capítulos, tags e hashtags de vídeos e Shorts do
  próprio canal; capa de vídeos e lives; palavras-chave, descrição e idioma do canal (pacote
  de `aplicar o canal`). Fora: visibilidade, exclusão, comentários, banner, trailer, seções e
  qualquer edição de Reel já publicado. Short não aceita capa pela API (tarefa do Studio).
- **Limites padrão** (o dono os confirma ao gravar a ordem): 3 vídeos com metadados por dia;
  5 capas por dia; no máximo 1 troca de título por vídeo; 28 dias de descanso por vídeo
  depois de qualquer mudança; vídeo com menos de 7 dias ou em "Testar e comparar" do Studio
  não é tocado; primeiros 3 dias em modo sombra (prepara e relata, não aplica).
- **Evidência.** Mudança só com dado: posição do vídeo na coorte do formato e da idade
  (`medir o canal`, Analytics, `medir redes`), pesquisa do nicho e conteúdo real do vídeo.
  Dado ausente continua ausente. `otimizar o vídeo` e o `youtube-max-optimizer` continuam
  valendo para metadados; título e descrição nunca saem só dos metadados antigos.
- **Aprendizado.** Cada mudança aplicada é um experimento em `seo_packaging.json` (antes,
  depois, data, padrão). A mesma idade é lida de novo depois. A regra de promoção de
  "Aprendizado e limpeza" decide: o padrão que melhora ao menos 10% sem piora crítica acima
  de 5% vira base em `config/knowledge/learned_patterns.yaml`; piora crítica desfaz a
  mudança a partir do snapshot. Um sucesso isolado é observação, não regra.
- **vidIQ.** Passa a poder rodar na rotina, dentro de 2.000 créditos por mês e 70 por dia,
  com contagem persistida em `storage/vidiq/credits.json`. Ao bater o teto, a rotina segue
  sem vidIQ; vidIQ nunca bloqueia a esteira.
- **Capa única.** A gramática da spec 014 vale para live, vídeo e Short (com o selo do
  formato); o provider `codex` (`codex exec` com `image_gen`, sem chave de API) é o primeiro
  da cadeia `codex,gemini,openai`.
- **Faixa Gemini (ordem do dono de 2026-12-11).** O gerador principal é o Gemini, de graça no app
  da conta Google do dono: `preparar capas` grava em `storage/cover_inbox/<vídeo>/` o prompt e a folha
  de referência do óculos; o dono gera e salva `gemini.png`; `receber capas` (ou o próximo `preparar
  capas`) usa essa imagem. Depois, o GPT (Codex) refina só os detalhes, sem mexer na estrutura: se o
  hash perceptivo ou a luminância mudarem além do limite, a versão refinada é descartada e fica a do
  Gemini. Imagem do Gemini por API exige cobrança e fica fora da cadeia padrão. Cota do Codex
  esgotada (`CodexQuotaError`) encerra o lote com o motivo no relatório; `CODEX_IMAGE_DAILY_LIMIT`
  limita as gerações por dia. O Gemini CLI segue `GEMINI.md`, que remete a `AGENTS.md`.
- **Óculos travado (ordem do dono de 2026-12-11).** O GPNVG-18 da capa é o que o Gemini desenhou.
  Nenhum outro modelo (GPT/Codex, Canva…) redesenha, redimensiona ou corrige o óculos: o refino recebe
  a proibição e, quando a caixa tem `protect.json`, os pixels originais dessa região são devolvidos
  depois do refino. Nas capas, a geração automática por outro modelo fica desligada
  (`CAPA_GERACAO_AUTOMATICA=1` religa); sem a imagem do Gemini, o vídeo aguarda na caixa. Vale até
  existir um método certo de desenhar o GPNVG-18. O recorte de referência está em
  `storage/reference_assets/nvg_gpnvg18/canonico-gemini-recorte.png`. Toda capa aplicada registra `provider`, hash da imagem e
  `style_version` em `live_thumbnails.json`.
- Mudança de código nunca é automática: o time propõe spec, o dono dá o OK e o commit só sai
  com "pode commitar".

### Aprendizado e limpeza

- Permanecem exatamente seis ledgers: `channel_performance.json`,
  `market_benchmarks.json`, `seo_packaging.json`, `live_performance.json`,
  `video_performance.json` e `shorts_performance.json`.
- Resultados são comparados apenas entre formatos equivalentes e na mesma idade
  de publicação. Estratégias só substituem a base quando melhoram pelo menos
  10% sem piora crítica superior a 5%.
- `live finalizou` permite substituir pesquisa bruta por resumo com fontes para
  os derivados. Após o primeiro lote diário com publicação verificada e
  consolidação nos seis ledgers, limpar os temporários pertencentes à sessão e
  o resumo; não aguardar confirmação adicional do proprietário. Antes desse
  sucesso, preservar os artefatos necessários para retomar o lote.
- A limpeza alcança apenas temporários com ownership comprovado da sessão.
  Credenciais, referências visuais, fontes, logos, ledgers, snapshots e outros
  runs são preservados.

## Gate para operações reais

Antes de otimizar ou escrever em um vídeo real, analise o conteúdo real, use
dados disponíveis do YouTube e do histórico do canal, persista um changeset e
produza um relatório `READY_FOR_REVIEW`. Nenhum teste ou golden flow local faz
write real. Uma escrita remota exige a ordem explícita correspondente e termina
somente após readback verificável.

## Reaproveitamento de Shorts em redes sociais

Por decisão do proprietário (2026-12-01, spec 002), o fluxo diário só prepara
os arquivos das redes (`storage/live_sessions/<sessão>/social/`: MP4 9:16
recodificado no FPS da fonte e legendas de Instagram e TikTok); o envio é feito
pelo proprietário nos aplicativos. A ordem abaixo continua disponível quando
os perfis estiverem configurados.

`publicar nas redes` autoriza um lote de até três Shorts públicos próprios para
os perfis vinculados de Instagram e TikTok. O primeiro lote tem um Short. O
assistente executa a revisão editorial local e o projeto persiste um
`READY_FOR_REVIEW` com mídia e hash, identidade de origem e destino, texto
e horário antes de enviar mídia ou agendar. A autorização cobre apenas esse
lote, com um registro por Short, rede e conta. Em caso de resposta ambígua,
reconciliar com o agendador antes de tentar criar outra publicação. As ordens
`listar shorts para redes` e `medir redes` não agendam posts. O agendador confirma
a publicação com estado enviado e link no destino.

### Lote de Reels com os melhores Shorts já publicados (spec 010)

Por ordem do dono de 2026-12-08, existe um segundo fluxo, temporário, para o Instagram
não esperar a equalização com o Short do dia. Ele não substitui nem altera o fluxo
acima: quando o Short do dia sair no YouTube e no Instagram no mesmo dia, o lote deixa
de ser usado.

- `preparar lote nas redes [--quantidade N]` é só leitura nas plataformas: ranqueia os
  Shorts públicos próprios do jogo de `social_backfill.game` pelas views do YouTube
  Analytics (`creatorContentType==shorts`), confere o `channel_id`, a visibilidade
  pública e os 180 s no YouTube ANTES de baixar, baixa cada um para
  `storage/social_shorts/backfill/`, valida 9:16 com áudio, registra o hash em
  `registry.json` e grava `review-draft.json` (com `audio_authorized: false`). Baixar o
  Short público do próprio canal por esta ordem é permitido; não se baixa conteúdo de
  terceiros.
- O registro do lote não entra no inventário do fluxo normal: o agendador automático
  (`publicar nas redes`) nunca publica um Short do lote com a legenda automática.
- `publicar lote nas redes --social-review <arquivo>` autoriza exatamente os itens da
  revisão (cena observada, motivo, legenda e `audio_authorized: true`, conferidos por
  quadros). Agenda só no Instagram, nos horários de `social_backfill.times`
  (`config/knowledge/publication_schedule.yaml`, America/Sao_Paulo), sem repetir Short
  já registrado nem ocupar um horário já agendado. As travas de 1 por dia, 7 por semana
  e 10 na fila do fluxo normal não valem aqui, por ordem do dono. Sem bucket de entrega,
  o Reel tem no máximo `social_backfill.instagram_max_seconds` (a Meta recusa o envio
  direto acima de ~40 s); a ordem recusa um clipe maior antes de enviar.
- O pacote registra `owner_order: "publicar lote nas redes"` com mídia, hash e horário. O
  agendador (`social-scheduler`) publica no horário e só marca `PUBLISHED` com a leitura
  de volta do link no Instagram; `UNCERTAIN` nunca é reenviado.

