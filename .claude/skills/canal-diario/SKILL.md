---
name: canal-diario
description: Rotina do canal com este projeto: configurar (primeiro uso), preparar a live, capa por prompt, anexar thumbnail, live ativa, live finalizada, publicar e status. Use quando a pessoa disser uma dessas frases ou perguntar como usar o sistema.
---

# Rotina do canal

Siga `AGENTS.md` (seções "Primeiro uso" e "Frases da rotina"). Resumo:

1. **Primeiro uso** — `configurar`: perfil (perguntas no chat) → Google (`configurar google --abrir`) → login (`configurar login`). Instagram é opcional.
2. **Antes da live** — `preparar a live` com o mapa/cenário do dia (`--cenario 'Everon no inverno'`). Mostre o bloco **COLE ESTE PROMPT** e peça a imagem gerada.
3. **Capa** — `anexar thumbnail --thumbnail <arquivo> --confirm-art`. O sistema ajusta para 1280×720.
4. **Live no ar** (OBS transmitindo) — só quando a pessoa disser `live ativa` ou `iniciar` (a mesma ordem, com conferência prévia; `iniciar --so-checar` só confere).
5. **Fim da live** — só quando ela disser `live finalizada` ou `finalizar` (o resumo fica em `resumo.md` na pasta da sessão): prepara e agenda Shorts/cortes/gameplay conforme `config/channel.yaml`.
   - `live finalizada` baixa a gravação inteira e leva mais de 1 hora: rode em segundo plano com `timeout` de pelo menos 9000 s e, passada a meia-noite, com `--session-id` e `--live-id` da live que acabou (senão pode pegar uma sessão antiga).
   - Sem Shorts? Confira o leitor de cenas (`which llama-mtmd-cli`, `DAILY_QWEN_*` no `.env`; instalado em 2026-12-12). Texto de um Short já preparado: `ajustar texto do short <id> --titulo-short ... --descricao ...` (local); só `publicar` agenda.
6. **Dia seguinte** — `status` e conferência no YouTube Studio (guia `docs/COMECE_AQUI.md`, parte 6).

Nunca rode `live ativa`, `iniciar`, `live finalizada`, `finalizar`, `publicar` ou `aplicar o canal` sem a frase na mensagem atual. Tokens e chaves nunca passam pelo chat.
