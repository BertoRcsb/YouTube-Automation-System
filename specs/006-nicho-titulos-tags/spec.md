# Spec 006 — Títulos, tags e hashtags no padrão medido do nicho

> Nível N2 · Data: 2026-12-05 · Status: implementada (lotes 1 a 3) com OK do dono; falta execução real nos derivados.
> Contexto: Pessoal · Projeto: existente.
> Ordens do dono (2026-12-05): "replicar os dados mais relevantes do nicho nos nossos vídeos"; formatos = **todos, inclusive a live**; tags de alcance (outros jogos e temas) = **em tags e hashtags**; lista fixa do nicho **liberada** nos derivados; "aplique também na preparação da live de hoje".

## Contexto e problema

- Os líderes PT-BR de Arma Reforger fazem cerca de 100 views por hora (VPH); os nossos 25 vídeos mais recentes têm VPH mediano de 0,3 e as lives ficam entre 1 e 5.
- As pontuações do vidIQ não puderam ser lidas: saldo 0 de 2.000 créditos, renova em 2026-12-13 20:28 BRT. A medição abaixo usa só dados públicos da API do YouTube.
- Os derivados (Shorts, cortes, gameplay) só aceitam tag cujas palavras aparecem no resumo ou nas falas do vídeo; as tags que o nicho usa quase nunca passam.

## Pesquisa (crivo)

Amostra: 95 vídeos de Arma Reforger dos últimos 90 dias, ordenados por views, quatro buscas (BR/pt e US/en, com e sem "ps5"), em 2026-12-05. Dados brutos: [research-youtube-2026-12-05.json](research-youtube-2026-12-05.json). VPH = views ÷ horas desde a publicação.

| Grupo | Vídeos / canais | Mediana de views | VPH mediano | Like/view | Duração |
|---|---|---|---|---|---|
| PT-BR, vídeo editado | 8 / 3 | 96 mil | 102 | 2,1% | 20 min |
| Internacional, vídeo editado | 23 / 17 | 201 mil | 144 | 1,4% | 30 min |
| Internacional, Shorts | 64 / 20 | 382 mil | 541 | 2,5% | até 1 min |
| Nossos 25 vídeos | — | 2 | 0,3 | — | — |

| Item | Fato / Suposição / Desconhecido | Fonte |
|---|---|---|
| Títulos líderes PT-BR são em primeira pessoa, com algo em jogo, uma palavra em caixa alta e sufixo "\| Arma Reforger", ~68 caracteres | Fato | amostra (ex.: "Defendi o Brasil contra uma Invasão Narco na Amazônia \| Arma Reforger", 631 mil views) |
| Tags PT-BR que não usamos: `arma reforger conflito moderno`, `simulação de guerra`, `arma reforger realismo`, `arma reforger jogo`, `arma reforger dicas`, `arma reforger mods`, `arma reforger server br`, `arma reforger cinematic`, `squad`, `arma 3`, `arma 4` | Fato | amostra |
| Tags internacionais que não usamos: `arma reforger update`, `arma reforger xbox`, `arma reforger realistic gameplay` | Fato | amostra |
| Shorts líderes quase não têm tags; usam hashtags no título: `#armareforger` (69), `#gaming` (47), `#milsim` (22), `#ps5` (22) | Fato | amostra |
| Shorts de canal pequeno que estouraram: um momento único de até 1 min, título de fala ou reação | Fato | amostra (canal de 161 inscritos, 64 mil views) |
| Nenhuma live entre os mais vistos | Fato | amostra |
| Copiar o padrão aumenta o nosso VPH | Suposição | a amostra só mostra quem deu certo (viés de sobrevivência) |
| Volume de busca, concorrência e nota por palavra-chave | Desconhecido | só o vidIQ; após 2026-12-13 |

Limites: PT-BR tem 8 vídeos de 3 canais (6 do mesmo canal); várias tags vêm só dele.

## Objetivo

Todo pacote do fluxo diário (live, Shorts, cortes, gameplay) sai com as tags e hashtags medidas no nicho e com título no padrão dos líderes, sem afirmar fato que a cena não mostra.

## Requisitos

- **RF-01** A live inclui, dentro dos 500 caracteres de tags, a lista fixa do nicho, logo depois dos termos ranqueados da pesquisa do dia e sem remover jogo, plataforma, mapa, termos de identidade e nomes do mapa na comunidade. A ordem da lista é a prioridade: o que não couber no orçamento fica de fora.
- **RF-02** A live inclui as hashtags de alcance `#arma3`, `#squad` e `#arma4`, em minúsculas, com no máximo 15 hashtags.
- **RF-03** Shorts, cortes e gameplay incluem a mesma lista fixa do nicho mesmo quando o resumo do vídeo não cita os termos; o filtro por evidência continua para todo o resto.
- **RF-04** Títulos de cortes e gameplay saem com o gancho na frente e o jogo no fim ("<gancho> | Arma Reforger"). Cada candidato registra uma conferência do padrão do nicho (primeira pessoa, palavra em caixa alta, jogo no fim, até 70 caracteres). A conferência é um aviso para a revisão editorial e **não bloqueia** preparar nem publicar. O texto em primeira pessoa continua sendo escrito na revisão editorial: o fluxo não inventa a voz nem o que está em jogo.
- **RF-05** Títulos de Shorts trazem o momento (resumo observado ou fala) e terminam com `#armareforger #gaming #milsim #ps5`; se não couber em 100 caracteres, as hashtags do fim saem primeiro e a do jogo fica.
- **RF-06** A lista fixa do nicho é versionada, com a data e a fonte da medição, e trocável sem mexer em código.
- **RNF-01** Nenhuma trava de autorização, idempotência, rollback ou readback muda. Nada é escrito no canal sem `live ativa` ou `publicar`.
- **RNF-02** Título nunca afirma vitória, morte, emboscada ou modo que o conteúdo não entrega (origins.md).

## Fora de escopo

- Reescrever a descrição editorial da live.
- Mudar o formato das lives ou a agenda de publicação.
- Notas de palavra-chave do vidIQ (rodada própria após 2026-12-13, teto de 60 créditos já aprovado).
- Regravar metadados de vídeos já publicados.

## Pronto quando

- [x] **CA-01** Dado um contexto Arma Reforger PS5 com mapa Texas, o pacote da live traz `simulação de guerra`, `arma 3` e `squad` nas tags, mantém os nomes do mapa na comunidade e custa até 500 caracteres.
- [x] **CA-02** O mesmo pacote traz `#arma3`, `#squad` e `#arma4`, tudo em minúsculas, com no máximo 15 hashtags.
- [x] **CA-03** A live de 2026-12-05 (sessão `2026-12-05-3`) foi preparada de novo, só localmente, com CA-01 e CA-02. Pacote `live-aacce18a…`, `READY_FOR_REVIEW`: entraram `arma 3`, `squad`, `arma 4` e `simulação de guerra` (29 tags, 500 de 500 caracteres) e as três hashtags (13 no total).
- [x] **CA-04** Um Short, um corte e uma gameplay preparados trazem a lista fixa do nicho nas tags, dentro do orçamento. (Provado em teste com mídia sintética; ainda sem execução real.)
- [x] **CA-05** Um corte preparado tem título "<gancho> | <jogo>" e traz a conferência do nicho com os motivos (por exemplo "sem primeira pessoa"); um título como "Defendi a base SOZINHO | Arma Reforger" passa sem motivos.
- [x] **CA-06** Título de Short termina com as hashtags do nicho, tem até 100 caracteres e nunca perde `#armareforger`.

## Plano

1. **Lote 1 — live (feito).** `tags_market` no perfil do jogo em `config/knowledge/series_templates.yaml`; `build_live_metadata` (`src/application/services/daily_research.py`) insere a lista depois dos termos ranqueados da pesquisa e antes de `tags_base` (antes deles, a lista expulsava termos medidos no dia, e um teste existente acusou); `hashtags_market` ganha as três de alcance; testes em `tests/unit/test_daily_research_service.py`.
2. **Lote 2 — tags dos derivados.** `build_media_metadata` (`src/application/services/daily_seo.py`) recebe a lista `tags_market` do perfil e a insere sem passar pelo filtro de evidência; `shorts_hashtags` alinhado às quatro do nicho.
3. **Lote 3 — títulos dos derivados.** `build_media_metadata` passa a montar "<gancho> | <jogo>" (cortes, gameplay) e "<gancho> <hashtags>" (Shorts, com `shorts_title_hashtags` do perfil); `niche_title_check` em `daily_title.py` devolve os motivos e `daily_media.py` grava em `title_niche_check` no candidato. Sem LLM: nada de texto inventado.

## Tarefas

- [x] **T1** `[RF-01, RF-06]` Criar `tags_market` no perfil `arma_reforger` com fonte e data. Verificação: teste CA-01.
- [x] **T2** `[RF-01]` Inserir `tags_market` nos candidatos de tag da live, respeitando o filtro de plataforma. Verificação: teste CA-01.
- [x] **T3** `[RF-02]` Acrescentar `#arma3`, `#squad`, `#arma4` em `hashtags_market` e atualizar o teste que as proibia. Verificação: teste CA-02.
- [x] **T4** `[CA-03]` Refazer `preparar a live` da sessão de hoje sem gerar imagem e conferir o pacote.
- [x] **T5** `[RF-03]` `[P]` Passar `tags_market` a `build_media_metadata` (chamadas em `daily_media.py` e `daily_optimize.py`); teste com resumo que não cita os termos.
- [x] **T6** `[RF-05]` `[P]` Criar `shorts_title_hashtags` no perfil e o sufixo de título de Short; teste CA-06. (`shorts_hashtags` do fluxo legado fica como está.)
- [x] **T7** `[RF-04]` Ordem gancho-jogo e conferência do nicho (aviso) para corte e gameplay; teste CA-05.
- [x] **T8** Atualizar `origins.md` (tags de alcance por ordem do dono) e o README.

## Pendências

- Título da live: o gancho de hoje ("Quem segura a fronteira do Texas hoje?") foi mantido porque veio do contexto da sessão. Trocar por um em primeira pessoa é decisão do dono.
- `arma reforger xbox` saiu da lista: o canal é PS5 e o fluxo já barra termos de outra plataforma.
- Execução real: os derivados da próxima `live finalizada` são os primeiros a sair com as regras novas. Candidatos já preparados não mudam.
