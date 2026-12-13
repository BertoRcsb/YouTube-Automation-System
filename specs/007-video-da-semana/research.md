# Pesquisa — Spec 007

Coletada em 2026-12-06. Dados brutos em [research/](research/).

## Fontes

| Fonte | O que deu | Arquivo |
|---|---|---|
| YouTube Analytics do canal, 90 dias | Totais, tipo de conteúdo, tráfego, buscas, dispositivos | números abaixo |
| API do YouTube, 61 canais, 150 uploads cada | Cadência, formato, títulos, horários, melhores vídeos | `research/canais-61-perfis-2026-12-06.txt` |
| Dez agentes de leitura e um crítico | Padrões por grupo, mapa do projeto, pesquisa web | `research/leitura-coortes-projeto-web.json` |
| Três arquitetos e três revisores | Desenho por área com caminho:linha | `research/desenho-revisado-por-area.json` |
| vidIQ sem créditos | 12 concorrentes rastreados, catálogo de custos | saldo 0 de 2.000 até 2026-12-13 20:28 |

Os e-mails de contato que alguns canais publicam na própria descrição foram trocados por `<email>` em `research/canais-61-perfis-2026-12-06.txt`; nenhum dado pessoal de terceiros fica no repositório.

## O canal (90 dias, só vídeos públicos)

| Formato | Por semana | Mediana de views | % das views | % das horas | Inscritos |
|---|---|---|---|---|---|
| Lives (1h43) | 4,6 | 76 | 20% | 86% | 14 |
| Shorts (26 s) | 5,7 | 175 | 71% | 6% | 12 |
| Vídeos de 4 a 25 min | 1,6 | 42 | 9% | 7% | 4 |

- Totais: 24.087 views, 437 horas, +39 e −9 inscritos.
- Tráfego: feed de Shorts 14.710, inscritos 4.864, busca 2.404, relacionados 1.009. 95% das views vêm de não inscritos; Brasil 75%.
- Busca: "arma reforger ps5" 294, "arma reforger" 75; o resto é cauda.
- Dispositivos: celular 73% das views; TV 8% das views e 42% das horas (lives).
- Público: homens de 25 a 34 (37%), 18 a 24 (18%), 35 a 44 (16%).
- Impressões e CTR não vêm pela API.

## O nicho

| Item | Fato, suposição ou desconhecido | Fonte |
|---|---|---|
| Canais PT-BR que crescem publicam 0,5 a 1,6 vídeo editado por semana, de 19 a 38 min | Fato | Operador Rigoroso (mediana 18.300), O Gustav Existencial (119.770), Leocharada (125.695) |
| Canal pequeno com poucos vídeos caprichados rende | Fato | O Alves: 28 vídeos, mediana 4.730; RickE: 8 uploads, mediana 42.575 |
| Live diária e volume não crescem | Fato | Gamer LevelUp 7,3 lives por semana, mediana 22; The Arma Ranger 7,9, mediana 27; Thi Santana TV 8,7 vídeos, mediana 308 |
| A live tem mediana de 2 a 10 vezes menor que o vídeo editado do mesmo canal | Fato | 18 canais com os dois formatos |
| Shorts de pares PT-BR: mediana de 366 a 785 | Fato | InfantariaBR, Instrutor Fuzileiro Naval, FEBRÃO GAMER, Ltx |
| Shorts que rendem têm 15 a 45 s e um único momento | Fato | 11 canais do grupo de Shorts |
| Título com primeira pessoa, papel, desvantagem e identidade brasileira aparece nos campeões | Fato (correlação) | cinco grupos |
| Copiar esse padrão aumenta as views do canal | Suposição | viés de quem deu certo; sem CTR nem retenção |
| Utilidade de PS5 (servidor para começar, configuração) tem vida longa | Fato | FEBRÃO GAMER 12.832; Ltx 4.316; YLS Gaming 120.309 |
| Update ou DLC gera picos | Fato | 1.9 em 2026-11-05; nenhum evento anunciado |
| Volume de busca e concorrência por palavra-chave | Desconhecido | só o vidIQ, depois de 2026-12-13 |
| Por que os vídeos longos do canal rendem pouco (impressões, CTR ou retenção) | Desconhecido | precisa do Studio ou do vidIQ |

## Achados no código

- `live finalizada` prepara até 5 Shorts, 3 cortes e 1 gameplay, sem teto (`daily_media.py`, `daily_graph.py`).
- Não houve rajada em 2026-12-04: são 9 vídeos longos privados e agendados, 2 por dia até 2026-12-10.
- Testes de `test_collect_metrics.py` gravam em `./storage`: 868 de 884 chaves de `video_performance.json` são de teste.
- A regra de promoção de 10% só é chamada em testes; as observações diárias têm valor nulo.
- O Whisper escolhe o idioma sozinho; um upload saiu sem idioma; o teto de IA não vale sem a variável de ambiente.
- Login do vidIQ: token de 30 minutos; o SDK não renova ao recarregar e usaria `/token` em vez de `/mcp/token`.

## Recursos do YouTube (pesquisa web, fontes na saída do agente)

- Nível de 500: 500 inscritos, 3 envios em 90 dias e 3.000 horas em 12 meses ou 3 milhões de views de Shorts em 90 dias.
- "Vídeo relacionado" em Shorts só existe no Studio.
- A ajuda oficial pede qualidade constante em vez de alta frequência e diz que o horário pesa pouco.
- "Testar e comparar" título e capa: disponibilidade incerta fora do Programa de Parcerias.
