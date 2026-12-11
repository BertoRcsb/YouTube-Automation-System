# Spec 017 — Melhoria contínua do canal (N3)

Data: 2026-12-11 · Plano aprovado pelo dono · Contexto: Pessoal, projeto existente.
Modelo de inspiração: Hermes Agent (Nous Research): ciclo fechado de aprendizado, rotina agendada
em sessão nova, delegação a subagentes baratos. Não existe skill "hermes" instalada; a pesquisa
está em `research.md`.

## O quê
Um ciclo diário e automático de **medir → pesquisar → ranquear → preparar → aplicar → aprender**
para o YouTube e o Instagram do canal, operado por um time de agentes (Hermes, Claude, Codex) que
só chamam ordens da CLI do projeto. Cobre: capas (inclusive as antigas, em lote), títulos,
descrições, capítulos, tags, hashtags, página do canal, legendas e horários dos próximos Reels, e
os critérios de edição dos próximos Shorts e vídeos da semana.

## Por quê
- Três estilos de capa convivem no canal e nada detecta capa fora do padrão.
- `medir o canal` nunca gravou uma medição real; os seis ledgers têm só marcadores vazios; a regra
  de promoção (10% / 5%) existe e ninguém a chama. Resultado medido não muda nada.
- O Codex CLI já gera imagem aqui sem chave de API, mas o projeto não o usa.
- Meta do dono: 500 inscritos e 3.000 horas (spec 007); o nicho PT-BR de Arma Reforger tem líderes
  com ~102 VPH contra 0,3 do canal (spec 006).

## Para quem
O dono do canal (Ronan), que não precisa editar arquivos nem rodar a rotina.

## Pronto quando
1. `CodexCliImageProvider` gera uma capa 16:9 real por `codex exec` e entra na cadeia de providers.
2. Existe estilo de capa único (`style_version: spec014`) para live, vídeo e Short; `otimizar o
   vídeo` usa o mesmo gerador.
3. `auditar as capas` classifica todas as capas do canal e grava `storage/channel_inventory/covers.json`.
4. `preparar capas` + `aplicar capas` trocam a capa de um vídeo, com snapshot, readback e desfazer.
5. `medir o canal` grava medições reais de 2, 7 e 28 dias; `medir redes` grava alcance, plays,
   salvamentos e compartilhamentos do Instagram nas mesmas janelas.
6. O vidIQ respeita o teto de 2.000 créditos por mês e 70 por dia, com contagem persistida.
7. Cada mudança aplicada vira experimento (antes, depois, data, padrão); a regra 10% / 5% promove
   ou desfaz; o que vence entra em `config/knowledge/learned_patterns.yaml` e é lido pela geração.
8. A ordem permanente grava limites e validade; `melhorar o canal` roda a rotina inteira, em modo
   sombra nos 3 primeiros dias, e entrega relatório diário.
9. O Hermes (ou o timer de reserva) roda a rotina todos os dias.
10. Nenhuma escrita remota acontece fora da CLI, do `OrderLedger` e do `PublicationGateway`.

## Restrições
- Título do mesmo vídeo: no máximo uma troca; descanso de 28 dias entre mudanças do mesmo vídeo.
- Vídeo com menos de 7 dias ou em "Testar e comparar" do Studio não é tocado.
- Visibilidade, exclusão, comentários, banner e trailer ficam fora. Short não aceita capa pela API:
  vira tarefa manual do Studio. Reel já publicado não é editado.
- Segredos só pelo cofre; o Hermes nunca recebe chave pelo chat.
- Commit só com "pode commitar", local, sem push. A mudança não commitada em `daily_workflow.py`
  (janela do OBS) não faz parte deste trabalho.

## Fato / suposição / desconhecido
- Fato: ver `research.md`.
- Suposição: a API do Instagram não edita legenda de Reel publicado.
- Desconhecido: login e custo do Hermes aqui; cota diária de imagens do Codex; se o Analytics
  entrega impressões e CTR; custo por tool do vidIQ (créditos renovam em 2026-12-13).
