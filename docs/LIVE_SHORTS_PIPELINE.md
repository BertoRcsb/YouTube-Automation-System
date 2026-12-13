# Esteira executável de Shorts a partir de lives

Esta é a especificação operacional para transformar uma live do
BertoRCSBPlays em Shorts. Ela não publica nada no YouTube. O último estado
local é `READY_FOR_REVIEW`; qualquer upload, alteração ou agendamento remoto
continua dependendo da aprovação humana explícita do changeset exato.

## Fontes de verdade

- Orquestração máxima: `.skills/arma-reforger-shorts-max/SKILL.md`
- Autoridade de otimização real: `.skills/youtube-max-optimizer/SKILL.md`
- Política editorial: `config/knowledge/shorts_editorial.yaml`
- Contrato de dados pesquisáveis: `config/knowledge/live_shorts_evidence.yaml`
- Snapshot-base histórico: `storage/working/shorts_research/2026-11-02/evidence_snapshot.json`
  (referência geral; nunca substitui a pesquisa corrente por candidato)
- Auditoria do canal: `storage/working/channel_audit/SESSION_2026-10-30_HANDOFF.md`
- Estado de aplicação anterior: `storage/working/channel_audit/apply_progress.json`

Nenhuma ausência vira zero e nenhuma indisponibilidade vira estimativa. Cada
fonte registra `AVAILABLE`, `UNAVAILABLE`, `STALE`, `FAILED` ou
`NOT_APPLICABLE`, a razão e o horário da coleta.

## Estados da execução

```text
CAPTURED
  -> ANALYZED
  -> REVIEW_REQUIRED
  -> READY_FOR_REVIEW
  -> [aprovação humana externa à esteira]
```

`CAPTURED` valida fonte, hash, resolução, FPS e áudio. `ANALYZED` reúne
transcrição, áudio, candidatos e pesquisa. `REVIEW_REQUIRED` exige assistir à
fonte e preencher os fatos de cada corte. `READY_FOR_REVIEW` só existe quando
conteúdo, metadados e render foram verificados localmente.

O corte histórico `Ag250vhucYQ-v2-test` está rejeitado: payoff em inventário,
loadout ou HUD crítico invalida o candidato, mesmo com booleanos positivos.
Faça nova revisão em workspace v2; se nada passar, gere `recording_brief.json`.

## Execução por live

1. O monitor grava a melhor fonte real disponível até 1080p:

   ```bash
   scripts/monitor_channel_live.sh
   ```

2. Ao terminar a live, use o comando local da esteira com o ID e a fonte. O
   comando exato e as opções ficam disponíveis em:

   ```bash
   python -m src.interfaces.cli.main live-shorts --help
   ```

3. A primeira passagem cria o diretório:

   ```text
   storage/live_capture/<LIVE_ID>/shorts_pipeline/
   ```

   Ele contém o manifesto da fonte, candidatos, contrato de review, pesquisa,
   render/QC e relatório. Rodar de novo com os mesmos dados é idempotente.

4. O detector pode sugerir janelas por marcadores, transcrição, cortes de cena
   e picos de áudio. Essas sugestões são apenas descoberta. Um candidato não
   é elegível sem revisão visual do evento e do contexto.

   No schema v2, preencha os timestamps e descrições de `hook`, `escalation`,
   `climax` e `payoff`, depois rode `live-shorts evidence`. O comando extrai os
   quadros da fonte, calcula hashes e cria `storyboard.v2.jpg`; somente o
   arquivo `markers.evidenced.v2.json` segue para `analyze`.

5. Para cada candidato, registrar obrigatoriamente:

   - trecho de origem e resumo factual;
   - inimigo/ameaça, progressão e payoff;
   - gancho no início e motivo para manter ou rejeitar;
   - uma única CTA contextual;
   - decisão de música e prova de licença, quando usada;
   - termo pesquisado, fonte da pesquisa e comparáveis;
   - título e descrição únicos, estritamente verdadeiros;
   - live/VOD selecionado como `Related video`.

   Registre a revisão estruturada com `make live-shorts-review LIVE_ID=LIVE_ID
   DECISIONS=/CAMINHO/review_decisions.json`, declarando reprodução integral,
   storyboard e notas de gancho, clímax, payoff, HUD, texto, áudio e zoom.

6. Renderizar sempre em `honest_graphic`, sem upscale e preservando até 60 FPS.
   O quadro 16:9 inteiro permanece visível; `center_crop` é bloqueado neste
   fluxo. Fonte nativa 1920x1080 gera
   1080x1920; fonte nativa 1280x720 gera 720x1280. A esteira reprova fonte
   abaixo de 720p e nunca chama material ampliado de Full HD real.

7. Fazer QC do arquivo final: resolução, FPS, áudio, duração, primeiro frame,
   legibilidade, mira/inimigo/HUD, clareza de rádio/tiros e hash. Rodar
   `live-shorts audit-render` para gerar comparativos fonte/render no gancho,
   clímax e payoff. Booleanos manuais sem esses quadros não passam.

8. Gerar o relatório `READY_FOR_REVIEW`. Ele precisa mostrar exatamente os
   arquivos, cortes, títulos, descrições, CTAs, música, vídeo relacionado e
   todas as limitações. Só depois o Ronan pode aprovar a mudança exata.

## Comandos Make exatos

Substitua os valores em maiúsculas por caminhos/IDs reais. `SHORTS_RESEARCH`
não possui valor padrão justamente para evitar reuso silencioso: informe
sempre um snapshot novo, específico para os candidatos desta live e capturado
há no máximo sete dias.

```bash
make live-shorts-prepare LIVE_ID=LIVE_ID SOURCE=/CAMINHO/source.mp4 SHORTS_RESEARCH=/CAMINHO/research.current.json
make live-shorts-evidence LIVE_ID=LIVE_ID MARKERS=/CAMINHO/markers.json
make live-shorts-analyze LIVE_ID=LIVE_ID MARKERS=storage/live_capture/LIVE_ID/shorts_pipeline/markers.evidenced.v2.json SHORTS_RESEARCH=/CAMINHO/research.current.json
make live-shorts-render LIVE_ID=LIVE_ID PACKAGE=/CAMINHO/review_package.json
make live-shorts-render LIVE_ID=LIVE_ID PACKAGE=/CAMINHO/review_package.json EXECUTE=true
make live-shorts-audit-render LIVE_ID=LIVE_ID PACKAGE=/CAMINHO/review_package.json RENDER_QC=storage/live_capture/LIVE_ID/shorts_pipeline/render_qc.generated.json
make live-shorts-finalize LIVE_ID=LIVE_ID PACKAGE=/CAMINHO/review_package.json RENDER_QC=storage/live_capture/LIVE_ID/shorts_pipeline/render_qc.audited.v2.json SHORTS_RESEARCH=/CAMINHO/research.current.json
make live-shorts-recording-brief LIVE_ID=LIVE_ID
make live-shorts-status LIVE_ID=LIVE_ID
make live-shorts-catalog
```

O primeiro `render` é dry-run e cria somente manifestos; `EXECUTE=true` roda o
FFmpeg local. Se houver música, acrescente
`MUSIC_LICENSES=/CAMINHO/music_licenses.json` ao `finalize`.

O grupo `live-shorts` é deliberadamente local: não importa cliente do YouTube,
não faz upload, não agenda e não publica. `finalize` para em
`READY_FOR_REVIEW`, com `publication_authorized=false` e `remote_writes=0`.

## Monitor da próxima live

`scripts/monitor_channel_live.sh` espera a próxima live nativa do PS5, captura
a melhor fonte real até 1080p e, após fechar o arquivo, executa automaticamente:

```bash
python3 -m src.interfaces.cli.main live-shorts prepare LIVE_ID SOURCE
```

Esse `prepare` automático não anexa pesquisa. A omissão é intencional: uma live
futura nunca deve herdar o snapshot geral ou antigo de outra execução. Depois
da revisão dos candidatos, colete a pesquisa atual e específica e passe o mesmo
arquivo explicitamente ao `analyze` e ao `finalize`.

## Workspace, arquivos e estado

Cada live usa `storage/live_capture/<LIVE_ID>/shorts_pipeline/`. Os artefatos
são locais, auditáveis e idempotentes:

- `pipeline_state.json`: estado atual e histórico de transições;
- `source.json`: caminho, probe, hash e gate de qualidade da fonte;
- `markers.template.json`: modelo seguro criado pelo `prepare`;
- `research_evidence.json`: snapshot atual realmente registrado, quando houver;
- `markers.json`, `candidates.json` e `review_template.json`: observações,
  ranking e gate de revisão visual;
- `markers.evidenced.v2.json` e `storyboard.v2.jpg`: quatro beats visuais,
  quadros da fonte e hashes;
- `renders/*.manifest.json`: plano dry-run; `renders/*.mp4`: renders executados;
- `render_qc.generated.json`: probe, hashes e QC criado pelo `render --execute`;
- `render_qc.audited.v2.json` e `render_comparisons/`: comparativos de gancho,
  clímax e payoff e verificações perceptivas;
- `review_decisions.json`, `approved_metadata.json`, `render_qc.json` e,
  quando aplicável, `music_license_manifest.json`: pacote final persistido;
- `ready_for_review.json`: changeset imutável aguardando aprovação humana;
- `evidence_manifest.json`: índice das evidências da execução.

Os estados persistidos são:

```text
CAPTURED -> ANALYZED -> REVIEW_REQUIRED -> READY_FOR_REVIEW
```

`status` apenas lê esse workspace e nunca consulta ou altera o YouTube.

## Decisão editorial

A prioridade é combate intenso com inimigo compreensível. O corte deve ser a
menor versão completa de `gancho -> progressão -> consequência/payoff`.
Brincadeira entre amigos é aceita quando qualquer espectador entende setup e
punchline. Caminhada, espera, menu, ação confusa, conversa genérica e clímax
fraco são rejeitados; música e efeitos não podem resgatar um corte fraco.

O histórico local favorece 15–25 segundos para um único evento e pede revisão
especial acima de 35 segundos. Isso é um prior do canal, não um limite
universal: a realidade do corte atual prevalece.

Cada candidato recebe notas de 0–5 para clareza, gancho, risco, progressão,
payoff e legibilidade final. O mínimo é 24/30, com clareza, payoff e
legibilidade final em pelo menos 4. O evento começa até 1,5 s e nenhuma espera
sem função pode passar de 2 s. Se nenhum candidato passar, gere um briefing de
gravação proposital de 15–30 s no PS5; não reduza o gate para cumprir volume.

## Pesquisa e SEO por Short

Não existe score que garanta alcance. Para cada corte, a ordem de evidência é:

1. realidade visual e sonora do corte atual;
2. Analytics do próprio canal;
3. vidIQ atual, quando disponível;
4. busca pública e comparáveis atuais;
5. histórico do canal;
6. estudos e heurísticas gerais.

O vidIQ estava sem créditos em 02/11/2026. Nesse estado, o relatório deve dizer
`VIDIQ_UNAVAILABLE_CREDITS`, usar pesquisa pública como fallback e nunca
inventar volume, concorrência ou score. A pesquisa precisa ser refeita para o
evento real de cada candidato quando os créditos voltarem.

Toda pesquisa usada em `analyze` ou `finalize` precisa ter `captured_at` com
fuso horário e idade máxima de sete dias. Ela também precisa ser específica por
candidato: partir do evento realmente observado no corte, registrar a consulta
e os comparáveis atuais e associar os IDs de evidência ao SEO daquele candidato.
Pesquisa geral do nicho pode orientar hipóteses, mas não substitui essa coleta.

Tente vidIQ por candidato quando houver créditos. Se estiver indisponível,
registre a fonte como `UNAVAILABLE` com a razão e use busca pública atual do
YouTube como fallback. Nunca preencha score, volume ou competição com zero,
estimativa ou valor lembrado de outra execução.

Título: evento concreto primeiro, seguido pelo termo pesquisado quando
verdadeiro. Descrição: primeira frase única e factual, com um ou dois termos
centrais naturais. Tags servem principalmente para grafias alternativas;
hashtag stuffing é proibido. O funil para a live/VOD usa `Related video`, pois
links em descrições e comentários de Shorts não são clicáveis.

Cada Short usa exatamente uma CTA contextual, com no máximo 48 caracteres, e
a descrição contém essa mesma CTA. O pacote também exige um
`related_video_id` válido de 11 caracteres para a live/VOD; `Related video` não
é opcional no funil.

## Aprendizado após publicação

Coletar 24 h, 7 d e 28 d por coortes comparáveis:

- Engaged views;
- Stayed to watch / viewed vs swiped;
- duração média e percentual médio assistido;
- likes, comentários, compartilhamentos e inscritos por 1.000 engaged views;
- termos e fontes de tráfego;
- curva de retenção, quando disponível.

Alterar uma variável por experimento e só promover padrão após observações
repetidas. Views brutas, horário ou um único vencedor não demonstram causa.
# Shorts v3: composições narrativas

O fluxo v3 é aditivo e grava somente em
`storage/live_capture/<LIVE_ID>/shorts_pipeline_v3/`; pacotes, aprovações e
renders v2 não são sobrescritos. Ele aceita eventos únicos e montagens de até
180 segundos, conserva `honest_graphic`, áudio nativo, a resolução da fonte mais
fraca aprovada e no máximo 60 fps, sempre sem upscale.

```bash
python3 -m src.interfaces.cli.main live-shorts compose LIVE_ID --scope auto
python3 -m src.interfaces.cli.main live-shorts copy-plan LIVE_ID --composition compositions.json
python3 -m src.interfaces.cli.main live-shorts build LIVE_ID --scope auto --max-outputs 3
# --execute renderiza MP4s locais; jamais publica.
```

`scope=auto` tenta primeiro uma narrativa documentada na mesma operação,
depois um tema documentado entre lives e, sem ganho narrativo, mantém eventos
fortes separados. `build` persiste alternativas, fontes/hashes, copy directions,
overlays, censura, stickers locais e o pacote final. O estado terminal continua
`READY_FOR_REVIEW`, com `publication_authorized=false` e `remote_writes=0`.

## Experimento de ação imediata e frequência

De 20/11 a 03/12/2026, o planejamento usa no máximo dois Shorts por dia, às
11h e 19h de Brasília. A publicação continua vinculada à aprovação `publicar`
do pacote exato. O planejador normal de Shorts exige uma leitura atual do
canal durante o experimento para evitar conflitos com envios existentes.

A captura concluída chama `live-shorts collect LIVE_ID SOURCE`. A coleta usa
quadros distribuídos e picos de áudio para levantar hipóteses. Uma segunda
análise visual usa quadros de meio em meio segundo para identificar início,
progressão, clímax e consequência. Áudio e transcrição servem de contexto.
A régua pondera impacto no primeiro segundo (30), retenção (25), ação (20),
qualidade audiovisual (15) e engajamento (10). Candidatos abaixo de 80,
dependentes de contexto ou com desfecho ausente ficam fora. O fluxo gera
prévias locais dos melhores candidatos, com áudio nativo e capa de um quadro
de ação disponível. O pacote final ainda pede revisão de metadados e de
identidade visual, incluindo a referência Geek Jogos quando fornecida. O vidIQ
apoia pesquisa de SEO quando houver acesso e créditos.

O Short do BMP de 06/11 é uma hipótese editorial informada pelo proprietário
(1.189 visualizações, um inscrito, nove tags e abertura imediata). O registro
dele fica fora da comparação quantitativa até haver idade de medição verificável.

O timer `shorts-experiment.timer` verifica a cada cinco minutos se há Shorts
confirmados no Studio e no recibo de agendamento com checkpoints de 24, 48 ou
168 horas. Os dados vão para `storage/working/shorts_performance.json`. A API
de Analytics agrega por data do Pacífico. Esses dados são guardados como
contexto diário e a comparação de idade usa somente observações feitas no
checkpoint, com tolerância de até 15 minutos. Exibições no feed e percentual
que escolheu assistir podem ser importados de observações do Studio quando
houver evidência da idade correspondente.

Para incorporar observações históricas da coorte de quatro por dia ou dados
do Studio, use `python3 -m scripts.monitor_shorts_experiment --import-snapshots ARQUIVO --report-only`.
O JSON tem uma lista `snapshots`, com `video_id`, `format` (`short`),
`cohort` (`four_per_day` ou `two_per_day`), `checkpoint_hours`,
`published_at`, `observed_at`, `source` e `metrics` por observação.
Registre as datas com fuso e preserve campos ausentes como `null`.
O relatório compara medianas com contagens por métrica e janela. O primeiro
relatório sai no encerramento dos 14 dias e a versão final espera os
checkpoints de 168 horas ainda abertos.
