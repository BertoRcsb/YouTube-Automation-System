# Handoff — Spec 006 (títulos, tags e hashtags no padrão do nicho)

Data: 2026-12-05 · Estado: lotes 1 a 3 implementados e testados; falta execução real nos derivados.

## Feito

- Pesquisa pública do nicho: 95 vídeos de Arma Reforger dos últimos 90 dias pela API do YouTube (só leitura). Dados brutos em `research-youtube-2026-12-05.json`; tabela e achados no `spec.md`.
- `config/knowledge/series_templates.yaml` (perfil `arma_reforger`): `tags_market` (16 tags, ordem = prioridade), `#arma3`/`#squad`/`#arma4` em `hashtags_market`, `shorts_title_hashtags`.
- Live — `src/application/services/daily_research.py` (`build_live_metadata`): `tags_market` entra depois dos termos ranqueados da pesquisa e antes de `tags_base`.
- Derivados — `src/application/services/daily_seo.py` (`build_media_metadata`): `tags_market` entra sem o filtro de evidência; título de corte e gameplay vira `<gancho> | <jogo>`; título de Short vira `<gancho> #armareforger #gaming #milsim #ps5` (a do jogo nunca sai).
- `src/application/services/daily_title.py`: `niche_title_check` (aviso: primeira pessoa, caixa alta, jogo no fim ou hashtag do jogo, até 70 caracteres). `daily_media.py` grava o resultado em `title_niche_check` no candidato.
- `origins.md` e `README.md` registram a regra.
- Live de hoje, sessão `2026-12-05-3`: preparada de novo só localmente com `DAILY_ART_AI=0`. Pacote `live-aacce18a…`, `READY_FOR_REVIEW`.

## Verificado

- `PYTHON_KEYRING_BACKEND=keyring.backends.null.Keyring python3.14 -m pytest tests/unit -q --no-cov`: 2473 passaram, 5 pulados.
- Suíte do fluxo diário com integração (`tests/integration/test_daily_workflow.py`): 222 passaram, 3 pulados.
- Pacote da live lido de volta: 29 tags, 500 de 500 caracteres; entraram `arma 3`, `squad`, `arma 4`, `simulação de guerra`; 13 hashtags; título inalterado.
- ruff e mypy não rodados.

## Pendente

- Nada foi escrito no canal: aplicar o pacote da live exige `live ativa`.
- Derivados: provado só com mídia sintética. A próxima `live finalizada` é a primeira execução real; candidatos já preparados não mudam.
- O texto em primeira pessoa dos títulos continua na revisão editorial; o fluxo só avisa em `title_niche_check`.
- A capa da live não foi regenerada (a sessão já estava sem imagem).
- vidIQ: login refeito em 2026-12-05; saldo 0 de 2.000, renova em 2026-12-13 20:28 BRT. Coleta de notas de palavra-chave aprovada com teto de 60 créditos, ainda não feita.
- Nada commitado.

## Decisões a conferir

- A lista do nicho ficou **depois** dos termos ranqueados do dia na live (antes deles expulsava termos medidos na pesquisa). Com o orçamento cheio, só o começo da lista entra.
- Tags de alcance vêm primeiro na lista (`arma 3`, `squad`, `arma 4`), por ordem do dono.
- `arma reforger xbox` ficou fora da lista (canal PS5).
- A conferência do título é aviso, não trava, para respeitar "sem confirmações intermediárias" do `origins.md`.
- Título de Short sem perfil de jogo (outros jogos) usa `<gancho> | <jogo>`.

## Próximo passo

Depois da próxima `live finalizada`, ler `title_niche_check` dos candidatos e reescrever os títulos em primeira pessoa na revisão editorial. Em 2026-12-13, rodar a coleta do vidIQ e revisar a ordem de `tags_market` com as notas de palavra-chave.

## Prompt de retomada

"Leia CLAUDE.md, origins.md, README.md e specs/006-nicho-titulos-tags/{spec,handoff}.md. A spec 006 está implementada e testada. Falta a execução real nos derivados e, a partir de 2026-12-13, a coleta de notas do vidIQ (teto de 60 créditos). Não escreva no YouTube sem `live ativa` ou `publicar`."
