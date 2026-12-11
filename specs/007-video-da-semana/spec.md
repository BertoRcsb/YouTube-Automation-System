# Spec 007 — do volume de cortes para o vídeo da semana

> Nível N3 enxuto · Data: 2026-12-06 · Status: aprovada pelo dono (plano em [plan-aprovado.md](plan-aprovado.md))
> Contexto: Pessoal · Projeto: existente · Pesquisa: [research.md](research.md) · Tarefas: [tasks.md](tasks.md) · Ritual: [quickstart.md](quickstart.md)

## Contexto e problema

O canal BertoRCSBPlays (181 inscritos) publica muito e cresce pouco: em 90 dias, 24.087 views, 437 horas e 30 inscritos líquidos. Cada live prepara até 5 Shorts, 3 cortes e 1 gameplay, e os vídeos longos automáticos têm mediana de 42 views. No nicho, quem cresce publica de 0,5 a 1,6 vídeo editado por semana, com história. A medição do próprio canal está quebrada: rodar os testes grava dados falsos nos arquivos de aprendizado.

## Objetivo

Trocar volume por qualidade e medir o efeito: 2 vídeos por semana de até 30 minutos com arco de história, 1 Short por dia do melhor momento, medição por vídeo em idades fixas e login estável do vidIQ.

## Decisões do dono (2026-12-06)

1. 2 vídeos da semana (de até 30 minutos; quarta e sábado, escolha do dono em 2026-12-07) e 1 Short por dia; cortes e gameplay automáticos por live deixam de sair. Atualizado em 2026-12-06: a primeira decisão era 1 vídeo por semana.
2. O dono só aprova título e capa; arco e montagem são propostos na sessão.
3. Meta: inscritos e horas até o nível de 500. As lives continuam.
4. Só português.

## Requisitos funcionais

- **RF-01** Rodar a suíte de testes não altera nenhum arquivo de `storage/`.
- **RF-02** O acesso ao vidIQ se renova sozinho com o refresh token guardado, sem navegador, e uma chamada que encontra a sessão vencida é repetida uma única vez.
- **RF-03** O gasto de IA de texto fica limitado a 10 centavos por dia mesmo sem a variável de ambiente.
- **RF-04** Todo pacote novo de derivado declara idioma pt-BR (texto e áudio).
- **RF-05** A transcrição do fluxo diário é feita no idioma do perfil do jogo (português).
- **RF-06** Os formatos preparados e publicados por `live finalizada` e a quantidade de Shorts por live vêm de `config/knowledge/publication_schedule.yaml`; sem a chave nova, o comportamento antigo permanece.
- **RF-07** A agenda respeita um teto diário por formato; o excedente vai para o próximo dia com horário livre.
- **RF-08** Um horário já passado nunca é reaproveitado. Complemento opcional (só se o ramo permitir sem risco; senão vira pendência no handoff): o caminho automático não publica na hora por falta de horário.
- **RF-09** O Short automático é o melhor momento confirmado da live, tem de 15 a 45 s e começa 1 s antes da ação (ou no início da fonte, se a ação estiver no primeiro segundo). Trechos escolhidos pelo dono continuam livres (3 s a 3 min).
- **RF-10** A gameplay escolhida pelo dono aceita uma abertura de 8 a 15 s no início, que pode repetir um momento do arco; os capítulos consideram a abertura.
- **RF-11** O resultado de `publicar` lista as tarefas manuais do Studio, incluindo "Vídeo relacionado" de cada Short apontando para o vídeo da semana mais recente.
- **RF-12** A ordem `medir o canal` lê o YouTube Analytics, grava por vídeo público as métricas com 2, 7 e 28 dias nos seis arquivos de aprendizado existentes e imprime o placar; nunca escreve no canal.

## Requisitos não funcionais

- **RNF-01** Nenhuma escrita nova no canal. `live ativa`, `publicar`, `otimizar o vídeo` e as ordens manuais de corte e gameplay continuam com o mesmo comportamento.
- **RNF-02** Nenhuma dependência nova. Nenhum segredo em log, teste ou commit.
- **RNF-03** Cada mudança tem um teste que falha antes e passa depois. Testes não usam rede.
- **RNF-04** Dado ausente continua ausente; nunca vira zero.
- **RNF-05** Continuam exatamente seis arquivos em `storage/learning/`.

## Fora de escopo

Tradução para inglês; título por IA; escolha automática do arco; fala transcrita no título do Short; palavras-chave do canal e playlists por API; regra automática de promoção; teto semanal; uso da coleta do vidIQ nas lives sem ordem por sessão.

## Pronto quando

- [ ] **CA-01** O SHA-256 dos seis arquivos de `storage/learning/` é igual antes e depois da suíte inteira.
- [ ] **CA-02** Com o token vencido no armazenamento, `connect()` faz um POST em `<mcp_url>/token`, grava o token novo e conecta; se o endpoint configurado for http ou de outro host, a renovação devolve `FAILED` sem nenhum POST e o token guardado fica intacto.
- [ ] **CA-03** Sem `DAILY_MARKET_BUDGET_CENTS`, o teto diário é 10 centavos.
- [ ] **CA-04** Um pacote novo de Short, corte ou gameplay traz `default_language` e `default_audio_language` iguais a `pt-BR`.
- [ ] **CA-05** A análise de mídia recebe `language == "pt"` e o cache com esse idioma é reaproveitado.
- [ ] **CA-06** Com `post_live.formats: [shorts]`, `live finalizada` prepara e publica só Shorts e o limite de Shorts por live chega à preparação da mídia; sem a chave `post_live`, os três formatos e o limite antigo (teste próprio para os dois casos).
- [ ] **CA-07** Com `shorts.max_per_day: 1`, cinco Shorts recebem cinco dias distintos.
- [ ] **CA-08** Um candidato com horário anterior já passado recebe um horário futuro novo.
- [ ] **CA-09** Com dois confrontos confirmados e limite 1, o Short escolhido é o de maior pontuação, tem de 15 a 45 s e começa 1 s antes do evento.
- [ ] **CA-10** `preparar a gameplay --gameplay ... --abertura ...` gera um vídeo que começa pela abertura e tem o capítulo `00:00 Abertura`; abertura fora de 8 a 15 s é recusada.
- [ ] **CA-11** O resultado de `publicar` de um Short traz a tarefa "Vídeo relacionado" com o link de edição e o vídeo alvo, sem mudar o pacote.
- [ ] **CA-12** Em teste com clientes falsos: `medir o canal` grava observações com valor numérico, a segunda execução não grava nada novo, vídeo privado é ignorado e a falha do Analytics vira status parcial. Na sessão, com o Analytics real: os totais de uma semana batem com a leitura manual.
- [ ] **CA-13** A suíte inteira passa.
- [ ] **CA-14** Depois da limpeza (T6): os seis arquivos de aprendizado (`channel_performance`, `market_benchmarks`, `seo_packaging`, `live_performance`, `video_performance`, `shorts_performance`) continuam existindo, há backup restaurável e não sobra chave `vid_*`, `explicit_*` nem do canal falso.
