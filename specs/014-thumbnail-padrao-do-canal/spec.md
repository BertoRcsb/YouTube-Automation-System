# Spec 014 — capa da live no padrão do canal (N2)

Data: 2026-12-09 · Plano aprovado pelo dono · Contexto: Pessoal, projeto existente.

## Spec
- **O quê:** o gerador do prompt da capa da live (`daily_epic_prompt.py`) passa a seguir a gramática das 14 capas aprovadas pelo dono e o universo visual do canal, com variação de layout e tipografia.
- **Por quê:** as capas geradas pioraram: NVG como binóculo ou "derretido", braços deformados, mão estendida, letras com gradiente e respingo, logos gigantes, cena sem coerência e verão no lugar do inverno confirmado. Causa: cenário ignorado, estilo fixo e saturado, operador vago, cena do banco com gesto para a câmera.
- **Pronto quando:**
  1. As referências estão guardadas em `assets/thumbnail_references/approved/`, com o README do mapa.
  2. O universo está editável em `config/knowledge/thumbnail_universe.yaml`.
  3. O prompt usa o cenário confirmado (inverno → neve), o operador e o armamento padrão, o inimigo genérico, a cena em três camadas, a barra de marca no topo e a assinatura no rodapé.
  4. O layout e a tipografia variam, evitando as últimas 5 capas.
  5. O motivo do fallback fica registrado.
  6. Os testes passam.
- **Restrições:** nada remoto; insígnias e nomes de grupos reais proibidos (canal sem pauta política); commit só com "pode commitar".

## Plano
Ver `~/.claude/plans/purring-prancing-reef.md` (cópia das decisões abaixo).
- Universo em YAML (operador, armamento, anatomia, esquadrão, inimigo, escala, climas, inverno, luz, primeiro plano, marcos por mapa, marca, assinatura, proibições).
- `LAYOUTS` L1–L5, `TYPE_STYLES` T1–T5 e `SEALS` no código; `pick_style` faz o rodízio.
- Copy em três níveis: `linha1` abertura (≤5 palavras), `linha2` principal (≤2 palavras), `linha3` "AO VIVO"; climas `noite` e `dia_destruido`.
- `write_daily_copy` passa a devolver `(copy, source, reason)`; o ledger grava `layout` e `tipo`.

## Tarefas
- [x] T1 Copiar as 14 capas e escrever o README (`assets/thumbnail_references/approved/`).
- [x] T2 Criar `config/knowledge/thumbnail_universe.yaml`.
- [x] T3 Reescrever `src/application/services/daily_epic_prompt.py`.
- [x] T4 Ajustar `_auto_art` em `src/interfaces/cli/daily_commands.py` (motivo, layout e tipo no `thumbnail-prompt.md` e no ledger).
- [x] T5 Reescrever `tests/unit/test_daily_epic_prompt.py`.
- [x] T6 Atualizar a exceção da spec 004 em `origins.md`.
- [x] T7 Atualizar a memória de estilo de thumbnail.

## Adendo 2026-12-09 (confirmação escrita do dono)
- **O quê:** o universo ganha cinco variantes de arma em rodízio (SR-25 7,62x51 com carregador de 30 ou tambor de 60, SIG MCX Spear 6,8x51, HK516 com EOTech + magnificador 3x, HK516 com luneta 1-6x), camuflagem e botas por bioma (inverno: MultiCam Alpine ou Marpat de neve com botas de gelo; mata: Marpat Woodland; deserto: Marpat Desert), colete muito pesado com joelheiras, vilas europeias com bairros e mata, morteiros e tom heroico. Novos marcos para Gulbrand e Dagestan/Daguestão (grafia a conferir).
- **Sem sangue** na capa: decisão do dono, por causa do risco de restrição no YouTube.
- **Pronto quando:** o prompt traz camuflagem e botas do bioma e uma das cinco armas, que gira entre as capas; "sangue" só aparece na lista de proibições; os testes passam.
- [x] T8 YAML (`armas`, `camuflagem`, `botas`, `equipamento`, `empunhadura`, `ambiente`, marcos novos, proibição de sangue).
- [x] T9 `biome()`, rodízio de arma em `pick_style`, montagem do OPERADOR; o ledger grava `arma`.
- [x] T10 Testes (25 no arquivo).
