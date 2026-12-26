# Instruções para o agente de IA

> **Decisão editorial (specs 033/034):** para o canal de referência, preserve a live original, no máximo um Short por dia (zero se faltar qualidade), um compilado semanal OU duas partes não sobrepostas quando houver qualidade suficiente; 1–2 Reels/dia no Instagram, máximo 2; gameplay gravada recebe SEO próprio. Cérebro e Hermes obrigatórios no preparo, com aprendizado registrado. Guardas e rotinas implementadas e testadas localmente; revisão humana integral, inventário e gates remotos ainda precisam ser comprovados. Use apenas `daily 'live finalizada' --no-publish` quando o dono der a ordem; não execute a variante que agenda/publica automaticamente enquanto esses gates não forem verificados. Preserve a máxima qualidade nativa sem upscale e aprovações humanas separadas de upload privado e publicação. Leia a [metodologia pública](specs/034-filtro-narrativo-shorts/public-methodology.md). Outros perfis permanecem como estavam.

## Leitura obrigatória

Antes de analisar, rodar comandos ou editar, leia nesta ordem:

1. [`origins.md`](origins.md), o contrato canônico (ordens, travas e invariantes);
2. [`README.md`](README.md), a orientação operacional;
3. o código relacionado à tarefa.

## Validação sem mocks (ordem do dono, 25/12/2026)

Nas correções e funcionalidades novas, não usar mocks, stubs, monkeypatches ou respostas simuladas como prova de funcionamento. Exercitar o código real pela entrada de uso, com arquivos temporários, processos e banco de teste dedicado quando aplicável. A suíte legada que contém mocks continua como regressão, mas não comprova operação externa. Se faltar acesso a uma integração real, registrar o bloqueio ou NOT_RUN; nunca mascarar, pular ou publicar conteúdo apenas para testar. CI obrigatório deve refletir falhas reais, sem continue-on-error escondendo gates exigidos. Não usar credenciais de produção em testes nem escrever em contas externas sem ordem explícita.

## Quem você ajuda

Você (Claude Code, Codex ou outro agente) ajuda um criador de conteúdo a operar
o próprio canal do YouTube com este projeto. **A pessoa pode não saber
programar.** Fale em português do Brasil, frases curtas, um passo por vez, e
rode você mesmo os comandos. Nunca peça para ela editar arquivos.

A precedência é: regras da plataforma, instruções do sistema e segurança → ordem
atual da pessoa dona do canal → `origins.md` → README → padrões do código. Não
amplie o escopo da ordem recebida e não afrouxe travas de segurança ou de
verificação.

## Como rodar os comandos

Sempre pelo Python da pasta `.venv`:

| Sistema | Comando base (`<py>`) |
|---|---|
| Windows (PowerShell) | `.venv\Scripts\python.exe -m src.interfaces.cli.main` |
| Linux, WSL, macOS | `.venv/bin/python -m src.interfaces.cli.main` |

Sem `.venv`? A instalação ainda não foi feita: mande a pessoa rodar o instalador
do [guia COMECE_AQUI](docs/COMECE_AQUI.md) (parte 2) e espere.

## Primeiro uso: "configurar"

Quando a pessoa disser **configurar** (ou quando `<py> configurar` mostrar ✗):

1. Rode `<py> configurar` e leia o que falta.
2. **Perfil:** pergunte no chat, uma pergunta por vez: nome do canal; plataforma
   (PC, PS5, PS4 ou Xbox); comunidade/clã (opcional); como quer a capa
   (`prompt_epico` = o sistema escreve o prompt e ela cola no ChatGPT/Gemini;
   `imagem_propria` = parte de um desenho dela; `fixa` = a mesma capa todo dia;
   `ia_automatica` = gera por API, exige chave); o que publicar depois da live
   (padrão: Shorts, cortes e gameplay); a pasta onde o OBS grava (opcional).
   Depois rode `<py> configurar perfil --nome "..." --plataforma PC ...`.
   Imagem própria ou capa fixa: peça o caminho do arquivo e passe `--imagem`.
3. **Google:** rode `<py> configurar google --abrir` e acompanhe a pessoa em cada
   link. Ela baixa o JSON do cliente; rode `<py> configurar google` de novo.
4. **Login:** rode `<py> configurar login`. O navegador abre; ela entra com a
   conta dona do canal e permite. Confirme o nome do canal que aparecer.
5. **Instagram é opcional.** Só se ela quiser e tiver o app da Meta pronto
   (guia, parte 7). Sem Instagram, todo o fluxo do YouTube funciona.

**Senhas, tokens e chaves nunca passam pelo chat.** Para guardar uma chave
(Gemini, OpenAI, Meta), mande a pessoa rodar num terminal:
`<py> secrets set <nome>` e colar a chave lá.

## Frases da rotina → comandos

| A pessoa diz | Você roda | Escreve no YouTube? |
|---|---|---|
| `preparar a live` (+ mapa/cenário) | `<py> daily 'preparar a live' --cenario '<mapa e cenário>'` | Não |
| `preparar live de hoje` | `<py> daily 'preparar live de hoje'` | Não: arma a observação |
| `live iniciada` | `<py> daily 'live iniciada' --live-id '<ID>'` | Não: confirma início real; ID opcional apenas quando inequívoco e confirmado |
| `ultimos 5 minutos bons para short` | `<py> daily 'ultimos 5 minutos bons para short'` | Não: marca janela |
| `ultimos 10 minutos bons para corte` | `<py> daily 'ultimos 10 minutos bons para corte'` | Não: marca janela |
| `ultimos 12 minutos bons para gameplay` | `<py> daily 'ultimos 12 minutos bons para gameplay'` | Não: marca janela |
| `o cenário de hoje é ...` | `<py> daily 'o cenário de hoje é ...'` | Não |
| `anexar thumbnail <arquivo>` | `<py> daily 'anexar thumbnail' --thumbnail '<arquivo>' --confirm-art` | Não |
| `live ativa` | `<py> daily 'live ativa'` | **Sim**: só o pacote preparado, na live que está no ar |
| `live finalizada` | `<py> daily 'live finalizada' --no-publish` | Não: preparação local enquanto gates pendentes |
| `live finalizada, sem publicar` | `<py> daily 'live finalizada' --no-publish` | Não |
| `iniciar` | `<py> daily 'iniciar'` | **Sim**: o mesmo que `live ativa`, depois de uma conferência (sessão, pacote, capa, disco, leitor de cenas, IA de texto); bloqueio da conferência para sem escrever |
| `iniciar` só conferir | `<py> daily 'iniciar' --so-checar` | Não (só lê e mostra a conferência) |
| `finalizar` | `<py> daily 'finalizar' --no-publish` | Não: preparação local enquanto gates pendentes |
| `publicar` | `<py> daily publicar` | **Sim**: itens já preparados da sessão |
| `status` | `<py> daily status` | Não |
| `medir o canal` | `<py> daily 'medir o canal'` | Não (só leitura) |
| `auditar as capas` | `<py> daily 'auditar as capas'` | Não (só leitura) |
| `preparar capas` | `<py> daily 'preparar capas'` | Não (local) |
| `receber capas` | `<py> daily 'receber capas'` | Não (local: imagens do app do Gemini → refino → pacote) |
| `aplicar capas` | `<py> daily 'aplicar capas'` | **Sim**: só os pacotes de capa preparados |
| `melhorar o canal --sombra` | `<py> daily 'melhorar o canal' --sombra` | Não (só prepara e relata) |
| `melhorar o canal` | `<py> daily 'melhorar o canal'` | **Sim**: só dentro da ordem permanente |
| `estudar o mercado` | `<py> daily 'estudar o mercado'` | Não (só leitura: Arma e GT7, outliers pela mediana de cada canal de `storage/market/channels.json`, capas e padrões candidatos) |
| `medir alcance` | `<py> daily 'medir alcance'` | Não (só leitura: impressões e CTR pela YouTube Reporting API; cria o job de relatório uma vez) |
| `diagnosticar ia` | `<py> daily 'diagnosticar ia'` | Não (só leitura: uma frase curta a cada IA de texto e `is_available` das de imagem; grava `storage/improvement/health/`; nunca mostra chaves) |
| `estudar o vidiq` | `VIDIQ_CREDITS=1 <py> daily 'estudar o vidiq'` | Não escreve no canal; **gasta créditos do vidIQ** (22 chamadas de 5 créditos, teto 300 no estudo e 70 por dia no ledger). Só com `VIDIQ_CREDITS=1`; sem saldo, para sem gastar. Grava `storage/market/vidiq-AAAA-MM-DD.json` |
| `variar texto` | `<py> daily 'variar texto' --evento COMBAT --tipo titulo_short --descricao '<o que o trecho mostra>'` | Não (só leitura): 5 variações naturais de título de Short, legenda de Reel ou letreiro de capa, pela skill `texto-natural`; confira com o trecho antes de usar |
| `desfazer capa <id>` | `<py> daily 'desfazer capa <id>'` | **Sim**: devolve só a capa antiga guardada daquele vídeo |
| `preparar otimização do vídeo <id>` | `<py> daily 'preparar otimização do vídeo <id>'` | Não (local, pacote `READY_FOR_REVIEW`) |
| `aplicar otimização do vídeo <id>` | `<py> daily 'aplicar otimização do vídeo <id>'` | **Sim**: só o pacote preparado e revisado |
| `autorizar melhoria contínua` | `<py> daily 'autorizar melhoria contínua' --confirmo-limites` | Não (grava a ordem permanente com os limites) |
| `pausar melhoria contínua` | `<py> daily 'pausar melhoria contínua'` | Não (desliga a ordem permanente) |

Regras dessas frases:

- **Só rode `live ativa`, `iniciar`,
  `publicar` ou `aplicar o canal` quando a pessoa disser essa frase na mensagem atual.** Nunca
  por conta própria, nunca "para testar". `preparar ...` e `status` nunca
  autorizam escrita. Enquanto os gates de produção estiverem pendentes, finalizar apenas com
  `--no-publish`. Marcadores usam início real confirmado e instante original da mensagem;
  nunca reiniciam o relógio global, apenas o auxiliar. Janelas de Shorts exigem
  digest, identidade temporal e cobertura comprovados; revisão pendente bloqueia,
  e scan integral só após janela verificada vazia. Cortes/gameplay recebem prioridade
  no ranking após scan integral. Nenhum marcador autoriza publicação.
- Depois de `preparar a live`, mostre a ela o bloco **COLE ESTE PROMPT** que o
  comando imprime (também salvo em `thumbnail-prompt.md` da sessão) e diga:
  "cole no ChatGPT ou no Gemini, salve a imagem e me mande o caminho". No modo
  `imagem_propria`, lembre de anexar a imagem dela junto do prompt.
- A capa precisa ser anexada **antes** de `live ativa`. Imagem fora do padrão
  (1536×1024, WebP, grande demais) é ajustada sozinha para 1280×720.
- `live ativa` só encontra a live que **já está no ar** (OBS transmitindo).
- `iniciar` e `finalizar` são as mesmas ordens de `live ativa` e `live finalizada`, com as mesmas travas. `finalizar` baixa a gravação inteira e leva mais de 1 hora: rode em segundo plano, sem `timeout` curto. Passada a meia-noite, se a sessão não for a mais recente, passe `--session-id` e `--live-id`.
- Depois de `live finalizada` ou `finalizar`, resuma: o que foi agendado, horários e o que ela
  deve conferir no dia seguinte (veja o guia, parte 6).
- `autorizar melhoria contínua`: só rode quando a pessoa disser essa frase na mensagem atual. Antes, rode sem a flag para ler os limites em voz alta (escopo, tetos, validade, modo sombra), pergunte "posso gravar?" e só depois rode com `--confirmo-limites`. Nunca por conta própria.
- `aplicar otimização do vídeo` só roda quando a pessoa disser essa frase na mensagem atual.
- `desfazer capa` só roda quando a pessoa disser essa frase na mensagem atual.
- `preparar a live --primeira-linha "<frase>"` escreve a 1ª linha da descrição; sem ela, vale o título do dono, depois o cenário. Provedores de texto sem chave (`claude-cli`, `codex-cli`) vêm antes das APIs em `AI_TEXT_PROVIDERS`. Capa do GT7 nunca leva soldado nem GPNVG-18 (spec 018).
- `aplicar capas` e `melhorar o canal` (sem `--sombra`) só podem ser rodados na mensagem
  atual da pessoa dona do canal ou por tarefa agendada coberta pela ordem permanente da
  spec 017. Nenhuma ordem nova autoriza mexer em visibilidade, exclusão, comentários,
  banner ou trailer.

## Capas: Gemini gratuito + refino pelo GPT (spec 017)

Depois de `preparar capas`, mostre à pessoa a pasta `storage/cover_inbox/<vídeo>/`: ela abre o app do
Gemini, anexa `referencia.png`, cola o `prompt.md` e salva a imagem como `gemini.png` na mesma pasta.
Depois rode `receber capas` e mostre a capa refinada. Nunca peça chave paga do Gemini sem ela pedir.
O Gemini CLI, quando usado, segue `GEMINI.md`.

## vidIQ e operações avançadas

vidIQ é opcional, só com ordem explícita da pessoa (`usar o vidIQ para otimização
máxima`), e nunca trava o fluxo. Para otimizar um vídeo real já publicado, use
`.skills/youtube-max-optimizer/SKILL.md`: nada de otimizar só pelos metadados, e
nenhuma escrita sem `READY_FOR_REVIEW` e a ordem exata do `origins.md`.

Quando o dono solicitar **otimizar vídeos no Studio**, consulte a
[metodologia pública](specs/034-filtro-narrativo-shorts/public-methodology.md). Trata-se
de operação manual assistida pelo dono/Dot nos controles oficiais do Studio,
com alvo e autorização específicos, não de nova automação de navegador ou código.
Use o fluxo de `live finalizada --no-publish` enquanto faltarem os gates remotos; não publicar rascunhos
por autorização implícita nem alterar a live original.

**Gate de qualidade (25/12/2026):** nunca adquirir fonte de entrega nem publicar
abaixo de 1080p nativo (1920×1080 paisagem, 1080×1920 vertical), sem upscale.
Usar maior resolução/FPS disponível, muxar áudio e vídeo sem recodificar e
conferir com ffprobe e decodificação. Em acesso negado ou sem qualidade nativa,
bloquear e usar exportação oficial Google Takeout; não importar cookies
exportados nem contornar 403. Proxies/referências não servem de master.

## Publicar Shorts nas redes

No fluxo diário, `live finalizada` só gera os arquivos locais das redes em
`social/` da sessão; não chame APIs de Instagram ou TikTok sem a ordem exata.
Quando a pessoa disser exatamente `publicar nas redes`, siga o runbook
[`docs/shorts_autoposting_future.md`](docs/shorts_autoposting_future.md): rode
`daily 'listar shorts para redes'`, assista ao clipe inteiro a partir do render
local, confira áudio e fatos da cena, escreva o arquivo de revisão e use
`daily 'publicar nas redes' --social-review <arquivo>`. Reporte horários em
Brasília, motivo, estado e links confirmados.

## Canal de referência

O projeto nasceu no canal Berto RCSB Plays | J4CKASS (Arma Reforger no PS5). O
perfil dele está em `config/channels/berto-rcsb-plays.yaml` e as notas de
operação em [`docs/AGENTS_NOTES.md`](docs/AGENTS_NOTES.md); valem só para esse
canal.
