# Metodologia publica: selecao narrativa de Shorts e Reels

## Objetivo e escopo

Selecionar acontecimentos de gameplay compreensiveis por si mesmos, evitando cortes incompletos, espera, menus ou promessas que o material nao comprova. O objetivo nao e preencher cotas. Esta metodologia e uma proposta testavel, nao uma declaracao de melhoria empiricamente demonstrada.

## Descoberta e evidencias

Sinais como volume, mudanca de cena, transcricao e atividade servem para descobrir candidatos, nao para comprovar narrativa. Validar contexto, desenvolvimento e consequencia observavel, incluindo punchline, humor, conversa, reacao ou evento visual sem fala. Identificar beats por timecodes, fonte e modalidade de evidencia, sem substituir a revisao audiovisual por escore automatizado.

Preferir 7–25 segundos quando o arco couber naturalmente; 21 segundos e uma hipotese de descoberta, nao meta obrigatoria. Aceitar ate 60 segundos se a narrativa exigir. Distinguir evento singular e montagem coerente. Episodios diferentes so podem integrar montagem tematica claramente declarada, sem inventar continuidade ou causalidade. Render multissegmento local de rascunhos com intervalos ordenados e ate 60 segundos foi exercitado com FFmpeg real usando fonte sintetica: crop nativo 1080x1920 sem upscale e audio da fonte preservado. Isso valida a capacidade local testada, nao a qualidade de fontes reais, montagem multi-episodio em producao, nem a liberacao de publicacao. Timeline, manifesto, probe e revisao integral de fonte/render continuam necessarios.

## Rubrica experimental v0

Cada dimensao vale 0 (ausente/inaceitavel), 1 (suficiente) ou 2 (forte). Registrar evidencia por dimensao, nao apenas a soma.

| Dimensao | Veto quando zero | Criterio |
|---|---|---|
| Contexto | Sim | O acontecimento e compreensivel sem informacao ausente. |
| Payoff | Sim | A consequencia ou reacao prometida aparece e pode ser verificada. |
| Legibilidade | Sim | Enquadramento, luz, foco e audio permitem entender o acontecimento. |
| Factualidade | Sim | Toda afirmacao corresponde a material verificavel; sem falsa continuidade. |
| Ritmo/entretenimento | Nao | O corte conserva valor sem espera ou filler. |

Maximo de dez pontos; o total nao remove veto, nem constitui autorizacao. Os limites sao experimentais. Preferir revisao por pessoas identificaveis e independentes, evidencia verificavel, hash da fonte e do master, manifesto da timeline, probe e aprovacoes aplicaveis. Mudanca de fonte, timeline, metadata ou render invalida a atestacao equivalente. Exigir 1080x1920 nativo sem upscale e audio inteligivel para master vertical; a resolucao horizontal nao prova a qualidade do crop. Se nenhum candidato passa, nao publicar. Respeitar limites de cadencia, deduplicacao e aprovacoes humanas; nao automatizar publicacao por escore.

## Marcadores durante a live

- Na barra de comando, "preparar live de hoje" arma a captura do cronometro sem inicia-lo; vincular ao inicio real confirmado da live, com live_id e UTC. "live iniciada" solicita confirmacao, sem substituir a hora real pelo instante do comando.
- Exemplos: "ultimos 5 minutos foram bons", "ultimos 10 minutos bons para corte/gameplay/short". Registrar instante original da mensagem, janela relativa ao inicio confirmado (limitada ao inicio da live) e tipo short/corte/gameplay/all.
- Cada novo marcador reinicia apenas o relogio auxiliar. O relogio global nunca reinicia. Marcadores de eventos distintos, inclusive janelas iguais/sobrepostas, permanecem no historico. Retries do mesmo evento sao idempotentes; deduplicar candidatos na triagem posterior.
- Tratar a janela como prioridade de descoberta, nao como rotulo positivo. Para Shorts, fazer primeiro scan limitado da janela somente se identidade temporal, digest da fonte e cobertura completa estiverem verificados. Caso requeira revisao, parar nesse estado; fallback para scan integral somente quando o scan verificado estiver vazio. Para cortes longos e gameplay, aplicar prioridade de ranking dos marcadores apos analise integral. Se falta live_id, inicio confirmado ou timestamp original, solicitar revisao manual, nunca inventar. Nenhum marcador dispensa os gates de qualidade, narrativa, cadencia e aprovacao.

### CLI local

Exemplos (com o ambiente virtual local do projeto):

```sh
.venv/bin/python -m src.interfaces.cli.main daily 'preparar live de hoje'
.venv/bin/python -m src.interfaces.cli.main daily 'live iniciada' --live-id <ID>
.venv/bin/python -m src.interfaces.cli.main daily 'ultimos 5 minutos bons para short'
.venv/bin/python -m src.interfaces.cli.main daily 'ultimos 10 minutos bons para corte'
.venv/bin/python -m src.interfaces.cli.main daily 'ultimos 12 minutos bons para gameplay'
.venv/bin/python -m src.interfaces.cli.main daily status
```

`--live-id` pode ser omitido somente quando a identificacao comprovada e unica da live estiver disponivel. O primeiro comando arma a observacao, e o segundo confirma o inicio real da live. Um comando de marcador reinicia apenas o relogio auxiliar; nunca o cronometro global.

## Referencias externas publicas

Metadados publicos podem sugerir hipoteses, mas nao substituem assistir aos videos.

- [SuperSilva: lista publica](https://digitalcreators.jp/en/channel/en/UCd2PL2yTgVV_hxRv9OJJRHg/videos/); exemplos [A](https://youtu.be/pogA3_qM_Ko), [B](https://youtu.be/_NFD35M_764) e [C](https://youtu.be/AEi26vCbqGc).
- [King Alex: lista publica](https://trari.com/en/c/kingalex338/); [exemplo](https://youtu.be/xSP3OqsU9W4).
- [Dizz](https://youtu.be/A9CYeFd6itI), [referencia BR](https://youtu.be/UVgogskJ6bk), [WOA Brasil](https://www.youtube.com/@woabrasil).

Nao inferir cortes, retencao privada ou cadencia real desses metadados. O [YouTube explica metricas de Shorts](https://support.google.com/youtube/answer/12220281) e a [mudanca de contagem de visualizacoes em 31/03/2025](https://support.google.com/youtube/thread/333869549), distinguindo inicios/replays de engaged views.

## Validacao e experimentos

1. Separar rotulos editoriais das metricas; dois revisores cegos para dados de desempenho na classificacao inicial, com adjudicacao de divergencias. Congelar conjuntos por live/episodio antes de calibrar.
2. Guardas deterministas estruturais foram implementados e exercitados offline, incluindo render local multissegmento com FFmpeg real sobre fonte sintetica. O gate valida estrutura e evidencia declarada, nao verifica autonomamente a revisao humana real. A auditoria audiovisual integral, calibracao em fontes reais, holdout independente e validacao produtiva com fontes reais permanecem pendentes; nenhum benchmark privado e divulgado aqui.
3. Cobrir testes de negativo duro (acao sem desfecho, promessa falsa, briefing truncado, espera, menu, geometria invalida), positivo de conversa sem pico visual, evento visual sem fala, timeline invalida, identidade/hash alterados, reserva/cadencia, marcadores tardios, retry, clamp, sobreposicoes, UTC/timezone e falta de timestamp.
4. Comparar baseline e novo fluxo em sombra: precisao/recall, falsos positivos/negativos por categoria, denominadores e indeterminados. Nao alegar eficacia real apenas pelos testes sinteticos.
5. Comparar D+1, D+3 e D+7 na mesma idade: percentual e duracao media assistida, engaged views, viewed/swiped (quando disponivel), views apenas como alcance/contexto. Separar faixa de duracao e tipo; testar uma variavel editorial por rodada, declarar limites e nao alegar causalidade de comparacoes observacionais.
6. Nenhuma aprovacao automatica, publicacao, promocao ou alteracao de agenda deriva desta metodologia; nao houve validacao de comportamento remoto nesta evidência de implementacao. Gates de revisao e autorizacoes exatas continuam obrigatorios.

Este arquivo contem somente criterios genericos, referencia externa publica e metodologia de teste. Resultados de audiencia, inventarios de videos, fontes e dados privados nao fazem parte da documentacao publica.
