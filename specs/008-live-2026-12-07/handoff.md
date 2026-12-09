# Handoff — Spec 008 (preparar a live de 2026-12-07, N1)

Data: 2026-12-07 · Estado: **preparada localmente, nada escrito no canal**.

## Feito
- `daily 'preparar a live' --cenario 'Everon no inverno'` → sessão `2026-12-07-1`, status `READY_FOR_REVIEW`.
- Pacote: `storage/live_sessions/2026-12-07-1/packages/live-f5354b13c68ed8c32565a56ba9b6e4301c35556e2dd3e6d6ca6fe9a6c8c04534.json`.
- Pesquisa `COMPLETA`: 10 canais BR + 10 internacionais, 25 vídeos próprios.
- Prompts das 4 famílias em `storage/live_sessions/2026-12-07-1/prompts-*.json`.

- Capa gerada pelo dono (ChatGPT/Gemini) a partir do prompt "A VILA ESTÁ QUIETA DEMAIS / EVERON NO INVERNO" (caminhão com estêncil, operador de costas, vila nevada). Aprovada pelo dono como "boa o suficiente" (2026-12-07 22:20). Redimensionada 1344x756 → 1280x720 JPEG e anexada com `daily 'anexar thumbnail'` em `storage/live_sessions/2026-12-07-1/thumbnail-owner.jpg` (sha256 53cf2e3e…5e39, válida, `art_attestation_required` = aviso, sem `--confirm-art`).
- Faixa da capa: "J4CKASS E BERTORCSB" (o dono tinha escolhido BERTORCSBPLAYS; a imagem aprovada saiu com BERTORCSB, que é o padrão do projeto).
- NVG da capa parece binocular de 2–3 lentes, não o quad GPNVG-18 que ele pediu; aceito pelo dono.

- **`live ativa` executado em 2026-12-07 ~22:30 por ordem do dono**: status `VERIFIED`, live `Xw_mtHzjDYc`, capa `custom`, readback de metadados e de capa conferidos, sessão em `LIVE_ACTIVE`. Se interrompido, retomar a mesma sessão/ordem; não registrar segunda ordem.
- Próximo: ao terminar a live, `daily 'live finalizada'` (ou `--so-encerrar` se já houver Short agendado no dia; conferir `daily status`).

- **`live finalizada` (2026-12-08 ~10:46)**: 1ª tentativa interrompida (sessão do Claude encerrou, download em 1587/4562 fragmentos); retomada produziu vídeo truncado (3174 s de imagem × 9128 s de áudio) → blockers "no video frame at 50%". Dono autorizou apagar os 5 arquivos de `source/` e rebaixar: VOD completo (9128 s, 1080p60, 5,1 GB, sha256 e836ac92…0d4ee). Resultado: `PUBLICAÇÃO_PROCESSADA` mas `shorts: SEM_TRECHOS_ELEGÍVEIS` (shortfall 1; `semantic_events` vazio; análise local determinística). Nada agendado, `social/` vazia (sem Reel/TikTok), nada escrito no canal. 12 capítulos gerados em `media/chapters.txt`. Sessão em `POST_PROCESSING`.
- Opções para o Short do dia: `--trecho HH:MM:SS-HH:MM:SS` escolhido pelo dono (3 s a 3 min), ou revisão por quadros dos picos de atividade (1:33:44 e 1:35:16 são os de maior "visual highlight"), ou sem Short hoje.

- **Short publicado/agendado (2026-12-08 ~10:5x)**: revisão por quadros dos picos → trecho do morteiro `00:16:00-00:16:35` (dono aprovou). `daily 'live finalizada' --session-id 2026-12-07-1 --trecho 00:16:00-00:16:35` → `SCHEDULED`, video `lJHL3fUj-74`, agendado 2026-12-09 12:00 BRT (15:00 UTC), 36 s no YouTube, capa de Short aplicada, sessão `CLEANED`. Título automático fraco: “é, vamos ver se vai dar 4A” (4A = provável erro de transcrição); dono edita no Studio ou pede `otimizar o vídeo`.
- Reel/TikTok (manual): `social/4c1fa1e0adaf267fd144.mp4` (1080×1920, 60 fps, 35 s) + `.json` com legendas. Tarefa manual do Studio: "Vídeo relacionado" do Short → `https://youtu.be/Xw_mtHzjDYc` em https://studio.youtube.com/video/lJHL3fUj-74/edit.

- Contexto do dono (2026-12-08): o morteiro é a tática "artilharia primeiro, depois o ataque a pé", servidor J4CKASS. Título escolhido para o Short: "O plano: artilharia primeiro, ataque a pé depois. Vai dar certo? #armareforger #milsim #ps5" (91 caracteres). **Ainda NÃO aplicado no YouTube**: o dono troca no Studio ou ordena `otimizar o vídeo lJHL3fUj-74`. Legendas de Instagram e TikTok já atualizadas localmente em `social/4c1fa1e0adaf267fd144.json` (backup do original no scratchpad da sessão).

## Verificado
- Título: `Everon no inverno | Arma Reforger PS5 AO VIVO`; 14 hashtags minúsculas (inclui `#arma3 #squad #arma4`); 29 tags.
- Descrição: 3455 bytes (alvo da origins ~5000).

## Pendente / pontos de atenção
- (RESOLVIDO 22:2x) Título escolhido pelo dono: "Everon congelada: você avançaria a pé ou de veículo? | Arma Reforger PS5 AO VIVO", aplicado com `daily 'o cenário de hoje é Everon no inverno' --title ...`. Esse comando refaz o pacote e SOLTA a capa (`keep_current`): depois dele é preciso rodar `anexar thumbnail` de novo (feito). Pacote final: `packages/live-99654ff9df4d46a….json` (policy `custom`, capa sha256 53cf2e3e…). Descrição segue com 3455 bytes (alvo ~5000), decisão pendente.
- (histórico) Título era descritivo; a memória pede gancho com curiosidade (ontem: "Quem sobrevive ao inverno de Everon?"). O contexto da sessão não tem `hook`.
- Descrição abaixo do alvo de ~5000 bytes.
- (RESOLVIDO em 22:20, ver Feito) Capa: geração automática caiu em `FALLBACK_PROMPT` (Gemini indisponível, OpenAI sem créditos, Anthropic 401). O prompt entregue é do banco (cena de pista ao pôr do sol, "FOGO CRUZADO"): não combina com inverno e usa a paleta antiga (fogo saturado); a preferência desde 2026-12-06 é composição sóbria, fotorrealista, letras integradas, poucas partículas. Falta prompt do dia + `anexar thumbnail`.
- `live ativa` NÃO foi dado. Sessões antigas: `2026-12-05-3` ainda `LIVE_ACTIVE`; `2026-12-06-1` `FAILED_RECOVERABLE` (download do VOD em curso às 20:26).
- Cuidado: rodar `daily` sem `PYTHON_KEYRING_BACKEND` nulo; com o backend nulo o token do YouTube some e a pesquisa sai INCOMPLETA (aconteceu na primeira rodada; refeita).

## Prompt de retomada
"Leia CLAUDE.md, origins.md e specs/008-live-2026-12-07/handoff.md. Sessão 2026-12-07-1 está READY_FOR_REVIEW. Falta ajustar gancho do título, descrição e capa (sóbria, inverno em Everon), anexar a thumbnail e só então esperar `live ativa` do dono. Use a skill cerebro."
