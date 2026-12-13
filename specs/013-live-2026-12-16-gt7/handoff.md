# Handoff — Spec 013 (live de Gran Turismo 7, Nitro Racing BR 4FUN, 16/12, N1)

Data: 2026-12-09 · Estado: **só planejado e registrado**; nada rodou no pipeline, nenhuma sessão aberta, nenhuma escrita remota.

## Spec (N1)
Objetivo: live de GT7 de 16/12 pronta para `live ativa` · Por quê: corrida de liga com regras e horário fixos, título e capa próprios · Pronto quando: (09/12) título, fatos e prompt de capa registrados aqui; (16/12) sessão `2026-12-16-N` com jogo Gran Turismo 7 em `READY_FOR_REVIEW`, título do dono exato no pacote e capa do dono anexada · Restrições: em 09/12 nada roda no pipeline; nenhuma escrita remota sem `live ativa`.

## Por que não preparar a sessão em 09/12 (fato do código)
- `src/application/services/daily_session_store.py:233-252`: sessão só vale no dia em que foi preparada ("A sessão informada não é uma preparação aberta de hoje").
- Uma sessão GT7 aberta antes do dia seria retomada pelo próximo `preparar a live` de Arma sem `--session-id`, misturando jogos.
- `src/application/services/daily_epic_prompt.py:141,157,165`: a capa por IA da live é fixa em Arma Reforger → rodar com `DAILY_ART_AI=0` e anexar a capa do dono.
- Perfil `gran_turismo_7` em `config/knowledge/series_templates.yaml:122` não tem `tags_market`, `hashtags_market` nem `live_description_template` → os fatos do convite entram por `--detail`.

## Decisões do dono (2026-12-09)
- Corrida: **quarta 16/12/2026, 20:30 BRT** (o convite está certo).
- Título: **"Corrida 4FUN da Nitro Racing BR: quem segura o S-FR até o fim? | Gran Turismo 7 PS5 AO VIVO"** (90 caracteres).
- Capa: Claude escreve o prompt; o dono gera a imagem e manda.
- Não listar gamertags dos outros pilotos na descrição.

## Fatos confirmados do convite
- Rodada 4FUN da liga Nitro Racing BR, no BB RaceWay; host NRBR_William.
- Pista High Speed Ring; carro Toyota S-FR Racing Concept '16; corrida de 40 minutos, qualy de 10 minutos.
- Um pit stop obrigatório; danos ligados; consumo de combustível 4x e desgaste de pneus 5x.
- Todos os compostos liberados, com o pneu médio de corrida obrigatório.
- Clima: manhã nublada (preset C02), tempo acelerado 4x.

## Prompt da capa (entregue ao dono em 09/12)
> Thumbnail de YouTube 16:9 (1280x720), fotorrealista e cinematográfica, para uma live de Gran Turismo 7 no PS5. Um Toyota S-FR Racing Concept, carro de corrida compacto com pintura de competição, contornando em alta velocidade a curva inclinada de um oval de alta velocidade, ângulo baixo de três quartos pela frente, leve motion blur no asfalto e nas zebras, outros dois carros iguais colados atrás. Manhã nublada, céu cinza claro, luz difusa fria, asfalto um pouco úmido refletindo, paleta sóbria e dessaturada com um acento laranja nos faróis e nas luzes de freio. Terço esquerdo calmo para o texto. Texto pincelado branco, grosso, integrado à cena com a mesma luz e textura: linha 1 "40 MINUTOS", linha 2 menor "SÓ UM PIT". No canto superior direito, o logo PS5 e o logo "GRAN TURISMO 7" pequenos e limpos. Sem marcas d'água, sem HUD, sem pessoas deformadas, poucas partículas.

## Passos de 16/12 (antes de entrar no ar)
1. `daily status`: confirmar se há outra sessão aberta no dia; se houver, usar `--session-id` em tudo.
2. Com o `.venv` (Python 3.14) e `PYTHON_KEYRING_BACKEND` exportado:
   ```bash
   DAILY_ART_AI=0 python -m src.interfaces.cli.main daily 'preparar a live sobre gran turismo 7' \
     --platform PS5 \
     --cenario 'High Speed Ring, Toyota S-FR Racing Concept, 40 minutos' \
     --title 'Corrida 4FUN da Nitro Racing BR: quem segura o S-FR até o fim? | Gran Turismo 7 PS5 AO VIVO' \
     --detail 'Rodada 4FUN da liga Nitro Racing BR, no BB RaceWay; host NRBR_William.' \
     --detail "Pista High Speed Ring; carro Toyota S-FR Racing Concept '16; corrida de 40 minutos, qualy de 10 minutos." \
     --detail 'Um pit stop obrigatório; danos ligados; consumo de combustível 4x e desgaste de pneus 5x.' \
     --detail 'Todos os compostos liberados, com o pneu médio de corrida obrigatório.' \
     --detail 'Clima: manhã nublada (preset C02), tempo acelerado 4x.'
   ```
3. Copiar a capa do dono para `storage/live_sessions/<sessão>/thumbnail-owner.jpg` e rodar `daily 'anexar thumbnail' --session-id <sessão>` (mesmo caminho da spec 012). Trocar o título depois solta a capa: reanexar.
4. Conferir o pacote: jogo GT7, título exato, nenhum termo "arma" em tags/descrição (`grep -i arma <pacote>` vazio), capa 1280x720 válida, pesquisa COMPLETA ou aviso de cobertura.
5. `daily 'live ativa' --session-id <sessão>` **só com a ordem do dono**, com a transmissão no ar.

## Pendente (fora do escopo)
- Capa por IA consciente do jogo (`daily_epic_prompt.py`) e `tags_market`/template de descrição para GT7: mudança de código, pede spec própria.
- Short pós-live: `_rank_short_moments` (`daily_media.py:781-787`) só aceita combate/explosão/morte/humor; para GT7 o Short sai por `--trecho` + `--titulo-short` do dono.

## Prompt de retomada
"Retome specs/013-live-2026-12-16-gt7/handoff.md: em 16/12, antes das 20:30, rodar os passos de 16/12 (preparar a live sobre gran turismo 7 com DAILY_ART_AI=0, título e --detail do handoff, anexar a capa do dono); `live ativa` só com a ordem do dono."
