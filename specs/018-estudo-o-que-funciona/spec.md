# Spec 018 — Estudo do que funciona, por dados, e as correções

Nível N3 (cérebro). Plano aprovado pelo dono em 2026-12-11 (Adendo 6 do plano da sessão).

## O quê
Um estudo completo, com dados reais, de títulos, SEO e capas que funcionam:
- canais grandes de games e de PS5;
- Arma Reforger e Gran Turismo 7;
- o próprio canal.

Com base no estudo, as correções no sistema de capas, de pesquisa e de aprendizado.

## Por quê
- As capas e os títulos de hoje seguem o gosto do dono e um banco genérico, não um resultado medido.
- A pesquisa cobre só um jogo e usa uma métrica fraca (views/hora).
- Não há CTR em nenhum lugar.
- O GT7 receberia capa de soldado com GPNVG-18.
- Não existe ordem para desfazer uma capa.

## Para quem
O dono do canal (Berto RCSB Plays | J4CKASS), que faz lives de Arma Reforger e de GT7 no PS5.

## Pronto quando
1. O ledger `channel_performance` (chaves `reach:<vídeo>:*`; o contrato mantém exatamente seis ledgers) tem impressões e CTR por vídeo, vindos da YouTube Reporting API (`channel_reach_basic_a1`). Se a API não estiver ativa no projeto do Google, a ordem `medir alcance` mostra como ativar e não falha.
2. Existe `storage/market/channels.json` com os canais de referência por grupo:
   - Arma BR, Arma internacional, GT7 BR, GT7 internacional, PS5 e games;
   - incluídos os 12 concorrentes do vidIQ (`storage/market/vidiq_competitors.json`).
3. Para cada canal, os últimos 50 vídeos trazem a razão **views ÷ mediana do próprio canal**, no mesmo formato (longo, Short ou live).
4. `specs/018-estudo-o-que-funciona/estudo.md` traz, para cada conclusão, o dado, a amostra, a fonte e a confiança: títulos, tags, horário, duração e capas (perfil objetivo + leitura visual) por jogo e formato, e o desempenho do nosso canal por estilo de capa.
5. O soldado e o GPNVG-18 só entram na capa quando o jogo é Arma Reforger. O GT7 tem o seu próprio universo visual.
6. A cena da capa vem das palavras do título antes de cair no banco genérico.
7. A ordem `desfazer capa <vídeo>` reenvia a capa antiga com ordem no ledger e readback.
8. O vidIQ é cobrado por tool no `CreditLedger` (70 por dia, 2.000 por mês), com o teto deste estudo em 300.
   - O saldo em 2026-12-11 é **0 até 13/12 23:28 UTC**; só os tools grátis rodam até lá.
   - A parte paga (outliers, "title_thumbnail_wins", nota de capa) fica para depois da renovação.
9. Os testes passam sem rede e sem crédito. Uma prévia de capa de GT7 e uma de Arma com a cena tirada do título são mostradas ao dono, sem aplicar.

## Restrições
- Não automatizar o YouTube Studio.
- Nada é aplicado no canal por este estudo.
- O GPNVG-18 continua travado (ver `memory/feedback-gpnvg18-so-gemini`).
- Commit só com "pode commitar".
