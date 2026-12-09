# Handoff — Spec 012 (preparar a 2ª live de 2026-12-08, N1)

Data: 2026-12-08 ~20:57 BRT · Estado: **preparada localmente, nada escrito no canal**. É a segunda live do dia, mais curta; a primeira foi a sessão `2026-12-08-1` (live `l78A3j86HPg`, spec 011).

## Spec (N1)
Objetivo: pacote da 2ª live pronto para `live ativa` · Por quê: segunda transmissão no mesmo dia precisa de sessão, título e capa próprios · Pronto quando: sessão `2026-12-08-2` em `PREPARED`, pesquisa `COMPLETA`, título do dono no pacote e capa anexada · Restrições: só local; não tocar na sessão `2026-12-08-1`.

## Decisões do dono (2026-12-08)
- Cenário: Everon no inverno (o mesmo da 1ª live).
- Título: "Segundo round em Everon: o frio perdoa quem volta? | Arma Reforger PS5 AO VIVO" (78 caracteres).
- Capa: reusar a da 1ª live de hoje ("QUANTO TEMPO / VOCÊ AGUENTA?").

## Feito
- `DAILY_ART_AI=0 daily 'preparar a live' --cenario 'Everon no inverno' --title '…' --detail 'Segunda live de hoje, sessão mais curta' --detail 'A primeira live de hoje está em https://youtu.be/l78A3j86HPg'` → sessão `2026-12-08-2`, `READY_FOR_REVIEW`. `DAILY_ART_AI=0` porque a capa já estava escolhida (sem tentativa de gerar arte por IA).
- Capa copiada de `2026-12-08-1/thumbnail-owner.jpg` para `storage/live_sessions/2026-12-08-2/thumbnail-owner.jpg` e anexada com `daily 'anexar thumbnail' --session-id 2026-12-08-2`.
- Pacote final: `storage/live_sessions/2026-12-08-2/packages/live-3b40febe483266ec678bc89a2caa120b1c38031b86a09b471c9667294520ab87.json`.

## Verificado
- Fase `PREPARED`; sem `live_order`, `live_result` nem `live_id`; sem `snapshots/` nem `remote_attestations.json` na sessão 2 (nenhuma escrita remota).
- Pesquisa `COMPLETA`: 10 BR + 10 internacionais, 25 vídeos próprios.
- Título exato no pacote; `thumbnail_policy: custom`, capa 1280x720 JPEG, sha256 `57128da14ab9…` (igual à da 1ª live), válida, `art_attestation_required` só como aviso.
- Descrição 3577 bytes com os dois fatos (`--detail`), 14 hashtags minúsculas, 29 tags (454 de 500 caracteres).

## Pendente
- `daily 'live ativa' --session-id 2026-12-08-2` só com a ordem do dono, com a transmissão já no ar. O comando vincula a transmissão **ativa**; se a 1ª (`l78A3j86HPg`) ainda constar como ativa, ele recusa com "multiple active broadcasts" sem escrever nada.
- Trocar o título refaz o pacote e solta a capa: reanexar depois.
- Depois da live: `daily 'live finalizada' --session-id 2026-12-08-2` (Short: máximo 1 por dia; conferir `daily status`).
- Sessão `2026-12-08-1` seguia em `POST_PROCESSING` às 20:57 (um `live finalizada --no-publish --trecho …` de outro processo rodou das 20:44 às ~20:5x); não foi tocada por esta spec.
- Descrição abaixo do alvo de ~5000 bytes (pendência conhecida das specs 008 e 011).

## Prompt de retomada
"Retome specs/012-live-2026-12-08-segunda/handoff.md: sessão 2026-12-08-2 preparada com título e capa; aguardar `live ativa` do dono e, ao fim, `live finalizada --session-id 2026-12-08-2`."
