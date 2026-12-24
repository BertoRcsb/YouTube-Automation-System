# Handoff — Spec 022 (live de 2026-12-19, Everon na neve no hardcore, N1)

Data: 2026-12-19 (live entrou no ar na madrugada de 20/12) · Estado: **no ar** (`LIVE_ACTIVE`, live `Zg0gbLUz_wI`).

## Spec (N1)
Objetivo: pacote da live de hoje pronto para `live ativa` · Por quê: ordem do dono ("Prepare a live de hoje: Mapa everon com neve. Estamos no modo hardcore lá") · Pronto quando: sessão `2026-12-19-1` em `READY_FOR_REVIEW`, pesquisa completa, título do dono, prompt da capa entregue, capa conferida e anexada, parecer do Hermes registrado · Restrições: nenhuma escrita remota; sem vidIQ; sem commit; o Hermes só lê.

## Decisões do dono
- D-01: história de hoje (corrigida pelo dono às 14h50) — **a campanha reiniciou e o mapa voltou ao zero**; continuam em Everon com neve; na campanha passada levaram **duas semanas** para tomar Everon inteira e desta vez deve ser mais difícil. (A primeira leitura, "tomamos tudo em 2 dias e o inimigo voltou mais forte", estava errada e foi descartada.)
- D-02: o dono escolhe o título entre 3 opções, antes da primeira rodada (evita refazer o pacote e reanexar a capa).
- D-03: capa só pelo prompt para o app do Gemini (o Codex caiu com o fim do ChatGPT Plus em 17/12); sem chamar API de imagem.
- D-04: o Hermes faz revisão independente, só leitura, do pacote e da capa.
- D-05: título escolhido pelo dono entre 3 opções — "A campanha zerou e voltamos pro começo: a gente aguenta de novo? | Arma Reforger PS5 AO VIVO" (93 bytes, letreiro de capa "AGUENTA DE NOVO?", inédito).

## Feito
- `preparar a live` (1ª rodada) criou a sessão `2026-12-19-1`. A descrição saiu com o cenário e o gancho **sem acentos** (erro meu ao montar o comando: "comeco", "dificil", "esquadrao").
- `preparar a live` (2ª rodada, `--session-id 2026-12-19-1`) com os mesmos dados **acentuados**. A capa ainda não tinha sido anexada, então refazer o pacote não custou nada.
- Comando usado (sem API de imagem, por causa do Codex fora do ar):
  `THUMBNAIL_IMAGE_PROVIDERS=none .venv/bin/python -m src.interfaces.cli.main daily 'preparar a live' --session-id 2026-12-19-1 --map Everon --mode PvE --cenario '<cenário>' --hook '<gancho>' --title '<título D-05>'`
- Prompt da capa entregue ao dono para o app do Gemini (nenhuma API de imagem foi chamada).

## Verificado (evidência)
- Saída: `status: READY_FOR_REVIEW`, `session_id: 2026-12-19-1`, `research_status: COMPLETA` (10 BR + 10 internacionais + 25 próprios), `title_source: owner`.
- Pacote: `storage/live_sessions/2026-12-19-1/packages/live-2142cd80d67181541d4fe9f4468c0a1c58e75c2ff62eb07063d330cdf9a4ceea.json`.
- Título: 93 de 100 bytes. Descrição: 4.002 bytes (teto 5.000). Tags: 30, somando 483 de 500 caracteres.
- Descrição, linhas 0 a 7: título + " Ao vivo no PS5!"; site `j4ckass.pages.dev`; Instagram `gameplay_do_berto`; o gancho da campanha zerada; "Mapa confirmado: Everon. Modo confirmado: PvE."
- Seções presentes: SOBRE ESTA LIVE, CURTE PVP? TESTA O NOSSO PVE HARDCORE, DE ONDE A GENTE VEIO, COMO A GENTE JOGA, PRA QUEM ESTÁ CHEGANDO AGORA, PRA QUEM JOGA NO PLAYSTATION, ASSISTINDO AO REPLAY?, MAIS DO BERTO RCSB PLAYS, PROCURANDO POR. 14 hashtags, todas em minúsculas.
- Capa: `art_auto.status: FALLBACK_PROMPT` **com** prompt (lista de provedores vazia, `reasons: []`), `thumbnail-prompt.md` gravado (5.985 bytes) com "Inverno:", "GPNVG-18", "folha de referência", marco de Everon e letreiro "AGUENTA DE NOVO?". Copy escrita pelo `claude-cli`.
- Hermes: `-s pacote-da-live,conferencia-de-capa` falhou com `unknown_skill` (mesmo sintoma dos crons). `git status` e os mtimes de `.hermes/skills/*/SKILL.md` ficaram **idênticos** antes e depois. Segunda tentativa sem `-s`, com os caminhos das skills dentro do próprio prompt.

## Arquivos tocados
- `specs/022-live-2026-12-19/handoff.md`, `specs/022-live-2026-12-19/hermes-revisao.md` (novos).
- `storage/live_sessions/2026-12-19-1/` (sessão nova, criada pela própria ordem).
- Nenhum arquivo de código, configuração ou skill foi alterado.

## Riscos / atenção
- Rodar `preparar a live` de novo com título ou cenário diferente apaga o pacote e solta a capa (`daily_workflow.py:203-207`).
- `publicar` sem `--candidate-id` publica os Shorts automáticos fracos (lição das specs 019 e 020).
- `finalizar` leva 1 h+: segundo plano, `timeout 14400`, sempre com `--session-id` e `--live-id`.
- O item "IA de texto" de `iniciar --so-checar` só vê se o binário existe; a saúde real é a do diagnóstico das 8h30.

## Rodada 3 (parecer do Hermes + decisões do dono, ~15h)
- Parecer do Hermes (`-t file`, sem `-s`, só leitura): confirmado que ele não alterou nada (`git status` e mtimes idênticos).
- Acertos dele que eu verifiquei: (a) "a campanha zerou" é ambíguo em PT-BR gamer; (b) as tags não traziam `j4ckass` nem `servidor j4ckass`; (c) o prompt da capa pede "esquadrão e dezenas de inimigos" e ao mesmo tempo "no máximo 2 figuras ao fundo"; (d) a cena repetia a 4ª neve seguida com blindados e helicóptero; (e) havia 2 pacotes na sessão (o ativo já era o acentuado).
- Onde discordei, com base em decisão anterior do dono: manter `arma 3`, `squad`, `arma 4` (tags de concorrente são propositais, memória de 2026-11-04) e manter 14 hashtags (o limite do YouTube é 15).
- D-06: trocar "zerou" por "reiniciou" no título.
- D-07: informar `--server '[BR] J4CKASS MISSIONS [PVE][CROSSPLAY]'`.
- Rodada 3 com título novo, servidor e "hardcore" no gancho: título 97 bytes, descrição 4.072 bytes, **27 tags somando 490 de 500 caracteres, agora com `j4ckass`, `servidor j4ckass` e o nome do servidor**. "hardcore" entrou na descrição, não nas tags (falta espaço no teto de 500).
- D-08: o dono gerou a capa no app do Gemini e mandou a imagem com a ordem "Use essa imagem".

## Conferência da capa (checklist `conferencia-de-capa`)
- Jogo certo (Arma Reforger, soldado): ✓
- GPNVG-18: 4 tubos, formato e encaixe corretos, nivelados. **Rebatido para cima**, não abaixado como o prompt pedia. É a posição das 14 capas aprovadas pelo dono, e o óculos é o que o Gemini desenhou (não pode ser redesenhado).
- Fuzil reto, coronha alinhada ao cano: ✓
- Dia: ✓ com ressalva (céu cinza de nevasca e fumaça, não o azul pedido).
- Um soldado em destaque, 2 figuras desfocadas ao fundo: ✓
- Letreiro: "AGUENTAMOS NOVAMENTE?", 2 palavras, 1 linha, topo, branco com contorno: ✓. O Gemini trocou as palavras de "AGUENTA DE NOVO?", mas o sentido é o mesmo do título.
- Sem selo, sem barra de marca, sem nome do canal: ✓
- Marca "PS5 | ARMA REFORGER" pequena no canto: ✓
- Sem sangue: ✓
- Repetição: letreiro inédito; cena de vila nevada com igreja na linha das anteriores, com variação (tanque em chamas, caça ao fundo).
- Desvio menor: olhos à mostra com lente transparente (o prompt pedia lente espelhada).
- **Veredito: APROVADA**, com as observações acima.

## Capa anexada e conferência (ordem do dono "Use essa imagem")
- O dono mandou a capa **pelo chat**, sem arquivo em disco. A imagem foi extraída do transcript da sessão
  (`~/.claude/projects/<projeto>/<session-id>.jsonl`, bloco `type: image` / `source.type: base64`) e salva em
  `storage/live_sessions/2026-12-19-1/thumbnail-gemini.jpg`.
- `daily 'anexar thumbnail' --session-id 2026-12-19-1 --thumbnail storage/live_sessions/2026-12-19-1/thumbnail-gemini.jpg --confirm-art`
  → `valid: true`, `issues: []`, `attested: true`, JPEG 1344×756 (16:9, passou intacta), sha256 `75c0723f…`, fase `PREPARED`.
- `daily 'iniciar' --so-checar` → `status: CONFERENCIA`, `preflight.status: OK` nos 7 itens: sessão aberta, sessão de hoje,
  pacote pronto, capa anexada, 878 GB livres, leitor de cenas disponível, IA de texto disponível.

## live ativa (ordem do dono, 2026-12-20 ~01:14 BRT)
- `daily 'live ativa' --session-id 2026-12-19-1` (sessão informada de propósito: já tinha passado a meia-noite).
- **VERIFIED**: live `Zg0gbLUz_wI`, `metadata_readback_matches: true`, `thumbnail_readback_matches: true`,
  `thumbnail_policy: custom`, `binding_persisted_before_write: true`, sessão em `LIVE_ACTIVE`.
- Título, descrição, tags e capa do pacote `live-*.json` ativo foram lidos de volta do YouTube e conferem.

## Pendente
- Ao fim da live, **só com a frase do dono**: `finalizar` ou
  `daily 'live finalizada' --session-id 2026-12-19-1 --live-id Zg0gbLUz_wI`, em segundo plano, `timeout 14400` (leva 1 h+).
- Depois dos derivados: revisar por quadros cada Short antes de publicar e usar `publicar` **sempre** com `--candidate-id`
  (sem ele, os Shorts automáticos fracos vão junto — lição das specs 019 e 020).
- Fora do escopo, só anotado: 27 caminhos sem commit; lote da spec 021 (662 vídeos); vídeo GT7 `rYb6eyKVrLQ` privado; Short fraco de 14/12; roadmap parado na 017; `-s` do Hermes não acha as skills do projeto.

## Prompt de retomada
"Retome specs/022-live-2026-12-19/handoff.md: live Zg0gbLUz_wI no ar (sessão 2026-12-19-1), Everon na neve com a campanha reiniciada; falta a frase do dono para finalizar."
