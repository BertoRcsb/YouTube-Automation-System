# Spec 005 — Gameplay gigante com os melhores trechos de todas as partes

> Nível N2 · Data: 2026-12-05 · Estende a [spec 003](../003-post-live-combate/plan.md) (gameplay) e a [spec 002](../002-live-derivados-sem-parada/spec.md) (agenda e publicação).
> Ordem do dono (2026-12-05): em vez de muitos Shorts, montar **uma gameplay gigante** com as partes realmente boas de **todas as partes** da live. Escolha dos trechos **automática**.

## Por quê

- Hoje a gameplay é **por sessão**, de **20 a 25 min** (`daily_media_limits.py`: `GAMEPLAY_MIN/MAX`) e usa **uma só fonte**. A live do dia saiu em partes (a live caiu e foi reiniciada), cada parte numa sessão com o próprio VOD.
- Nenhum caminho junta trechos de VODs diferentes num vídeo só.
- Shorts de Arma Reforger têm teto baixo de audiência (mediana de 35 views); o volume está no vídeo longo.

## O quê

Uma ordem nova, `daily 'preparar a gameplay gigante' --partes <sessão>,<sessão>,...`, que:

1. lê o VOD de cada sessão listada (o do próprio canal, já validado);
2. pontua os trechos de cada parte com a mesma análise que já existe (energia de cena e áudio, eventos semânticos, transcrição) e descarta os de baixo valor;
3. escolhe os melhores trechos **entre todas as partes**, em ordem cronológica, até o tempo-alvo;
4. renderiza **um vídeo único**, com capítulos por parte e por trecho;
5. registra **um candidato** `gameplay` com título, descrição, tags e capa próprios, **sem publicar nada**.

## Pronto quando

- **CA-01** O vídeo final tem entre **45 e 75 min** (alvo de 60), 1080p quando as fontes tiverem, áudio contínuo e sem corte no meio de frase quando houver transcrição.
- **CA-02** Todo trecho vem de uma parte listada, com o intervalo de origem, o hash da fonte e o motivo da escolha registrados. Nenhum trecho de baixo valor (menu, lobby, tela parada, servidor caído) entra.
- **CA-03** Nenhuma parte fica com **menos de 10%** nem **mais de 60%** do tempo total, a menos que a parte seja curta demais (nesse caso entra o que houver de bom).
- **CA-04** O candidato traz capítulos com o tempo do **vídeo editado**, título sem marcador provisório e descrição com o link de cada live de origem (regras da spec 003).
- **CA-05** Parte cujo VOD ainda não está pronto (`post_live`, truncado ou sem 720p) **não bloqueia** as outras: a ordem avisa quais ficaram de fora e pode ser refeita depois com `--reabrir`.
- **CA-06** Nada é escrito no YouTube. Publicar continua com `publicar` (agenda de gameplay das 17h, a partir de D+2, spec 003).
- **CA-07** Rodar de novo com as mesmas partes reaproveita o que está íntegro (fonte, análise e renders com hash batendo).

## Restrições

- Sem mudar travas de autorização, idempotência, rollback ou readback. A gameplay por sessão (20–25 min) continua como está.
- Só gravação própria: os VODs vêm do canal autenticado (`fetch_own_vod`), nunca de terceiros.
- Sem afirmar fato que a cena não mostra (vitória, morte, emboscada) no título ou na descrição.
- Render longo: deve sobreviver a reinício do WSL (retomada pelo mesmo comando, como nos Shorts).

## Suposições (a confirmar)

- **Duração-alvo de 60 min** (45–75). Você disse "gigante" mas não deu o tempo.
- As partes são as sessões listadas por você em `--partes`; não adivinho quais sessões entram.
- A capa é a da própria live (`thumbnail-owner.jpg`) com a identificação **GAMEPLAY**, como na spec 003.
- Os trechos ficam em **ordem cronológica** (parte 1, depois 2, depois 3), sem transições especiais.

## Desconhecido

- Se o VOD da Parte 2 terá 720p ou mais quando o YouTube terminar de processar. Hoje está em `post_live`.
- Quanto tempo o render de 60 min leva nesta máquina (os renders de 20–25 min são o único dado, ainda não medi).

## Plano

1. **Seleção entre fontes** — novo `src/application/services/daily_gameplay_gigante.py`: para cada parte, chama a análise existente (`daily_media._analysis`, `_activity_moments`, exclusão de baixo valor) e junta os trechos pontuados numa lista única; escolhe os melhores até o alvo respeitando CA-03.
2. **Render multi-fonte** — estender o render linear (`daily_media._render_linear/_render_locked`) para aceitar segmentos de **mais de um arquivo**, concatenando por ffmpeg com re-encode de pontos de corte; mesmo perfil de qualidade da gameplay atual.
3. **Candidato e metadados** — registrar um candidato `gameplay` numa sessão de compilação (`compilacao-AAAA-MM-DD-N`) com as fontes e o hash de cada VOD; título, descrição, tags e capítulos pelo gerador editorial da spec 003.
4. **Ordem no CLI** — `preparar a gameplay gigante` com `--partes` (obrigatório), `--alvo-min` (padrão 60) e `--reabrir`; mensagem clara por parte pendente (CA-05).
5. **Testes** — fontes sintéticas curtas (ffmpeg) provando CA-01 a CA-03, CA-05 e CA-07; teste de que nada chama a escrita remota.

## Tarefas

| # | Tarefa | Depende de | Verificação |
|---|---|---|---|
| T1 | Seleção de trechos entre várias fontes e regra dos 10%/60% | — | pytest dos CA-02 e CA-03 |
| T2 | Render multi-fonte com retomada | T1 | pytest + `ffprobe` da duração e dos streams |
| T3 | Candidato, capítulos e metadados da compilação | T1 | pytest dos CA-04 |
| T4 | Ordem `preparar a gameplay gigante` e tratamento de parte pendente | T2, T3 | pytest do CA-05 e CA-06 |
| T5 | Documentar no README e gravar o handoff | T4 | leitura do README |

T2 e T3 podem rodar em paralelo depois de T1 (arquivos diferentes). A execução real só acontece quando todas as partes que você quiser tiverem VOD pronto.

## Fora do escopo

- Excluir vídeos remotos (o projeto não tem caminho com trava para isso).
- Publicar ou agendar (fica em `publicar`).
- Gameplay por sessão de 20–25 min, Shorts e cortes (seguem como estão).

## Atualização de 2026-12-05 (primeira execução real)

- **`--foco combate`:** a pontuação passa a priorizar som impulsivo (pico alto e curto: tiros e explosões) e menos conversa alta. `DAILY_GIGANTE_PRESET` troca o preset do x264 (padrão `slow`; `veryfast` ou `fast` para render mais rápido).
- **Intensidade não é combate.** Só pelo áudio, menu de arsenal, tela de morte e carro dirigindo pontuam alto, e uma parte inteira com ruído constante levou o teto de 60% do vídeo. Para "melhores momentos de combate" o fluxo real foi: densidade de estampidos como ponto de partida, revisão de três quadros por candidato (42 candidatos, 16 aprovados) e varredura de tela preta e imagem parada no vídeo final, com corte por cópia de quadros-chave.
- **Duração:** o vídeo de combate saiu com 23m37s. Foge dos 45 a 75 min do CA-01 por ordem do dono (só combate), porque as Partes 2 e 3 têm pouco combate.
- **Data da sessão:** a sessão de compilação usa a data local da live da primeira parte, a que o gate de publicação confere. Antes usava o dia da montagem e a publicação era recusada.
- **Gate de publicação x CA-01:** `daily_publication._validate_media` aceita gameplay de no máximo 1500 s e lê a duração de `report.quality.ffprobe`. Uma gameplay de 45 a 75 min não passa. Mudar isso exige decisão do dono e vai junto com a agenda de vídeos longos.
- **Editar o vídeo depois do render** exige atualizar `qc` e `report.quality` (duração, bitrate), `end_seconds`, `video_sha256`, capítulos e o idioma (`default_language` e `default_audio_language` em `pt-BR`; sem isso o upload herda `en-US` do canal e a leitura de volta falha).
- **Capa de derivado já agendado** só se troca pelo Studio: `thumbnail apply` está bloqueado de propósito (sem OrderLedger) e a sessão publicada não aceita `anexar thumbnail`.
