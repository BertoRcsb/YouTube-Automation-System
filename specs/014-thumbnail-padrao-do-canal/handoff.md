# Handoff — Spec 014 (capa da live no padrão do canal, N2)

Data: 2026-12-09 · Estado: **implementado e testado localmente; nada commitado; nada remoto.**

## Feito
- 14 capas aprovadas em `assets/thumbnail_references/approved/` (`NN_<mapa>_<layout>_<tipografia>_<gancho>.webp`), com o README do mapa de padrões.
- `config/knowledge/thumbnail_universe.yaml`: operador (FAST high-cut, GPNVG-18 rebatido para cima, pack de bateria, balaclava, óculos espelhados), armamento (SR-25 7,62x51 silenciado, laser/IR, bipé, batente Magpul, carregador estendido), esquadrão, inimigo genérico sem insígnias, escala de guerra total, climas `noite`/`dia_destruido`, inverno, luz, primeiro plano, marcos por mapa, marca, assinatura e proibições.
- `src/application/services/daily_epic_prompt.py` reescrito:
  - `load_universe` dá erro claro quando falta uma chave;
  - `LAYOUTS` L1–L5, `TYPE_STYLES` T1–T5 e `SEALS`, com `pick_style` fazendo o rodízio contra as últimas 5 capas;
  - `is_winter` lê o cenário;
  - `HEADLINE_BANK` e `WINTER_HEADLINES` no formato abertura/principal, com `{MAPA}`;
  - `SCENE_BANK` em escala grande, sem gesto para a câmera;
  - `write_daily_copy` devolve `(copy, source, reason)`.
- `src/interfaces/cli/daily_commands.py` (`_auto_art`): o `thumbnail-prompt.md` ganha o motivo do fallback, o layout, a tipografia e o selo; o resultado ganha `copy_reason`; o ledger grava `layout` e `tipo`.
- `tests/unit/test_daily_epic_prompt.py` reescrito (17 testes).
- `origins.md`: a exceção da spec 004 agora cita a gramática e o universo (ordem de 2026-12-09).
- Memória `feedback-thumbnail-style-preference.md` atualizada.

## Verificado
- `pytest tests/unit`: 2767 passaram, 5 pulados (antes do último ajuste do layout L5 e da capitalização); depois do ajuste, `test_daily_epic_prompt.py` tem 17 testes passando e o `ruff` não acusa nada.
- Prompt gerado só em memória para a sessão `2026-12-09-1` (banco, sem LLM, sem gasto): L5/T3, "A VILA ESTÁ / CERCADA / AO VIVO", Everon no inverno com neve, marca no topo e assinatura no rodapé. Saída em `/tmp/claude-1000/-home-ronan-Projects-YouTube-Automation-System/5f5685c7-4bc0-4c33-93ec-b3750ca028a7/scratchpad/prompt-novo.md` (versão anterior ao ajuste do L5).
- Não rodei `preparar a live` de novo: com `DAILY_ART_AI=0` a arte é pulada e o prompt não é gravado; sem essa variável, a preparação tentaria os providers de imagem.

## Pendente
- O dono confirmar o armamento: modelo do silenciador ("Tango"?) e carregador de 30 ou tambor de 60. Depois, editar `armamento` no YAML.
- Gerar no GPT e no Gemini com o prompt novo e conferir o NVG, a arma, os braços, a escala e os logos.
- A copy por LLM não foi testada de verdade hoje: as duas preparações caíram no banco. Agora o motivo aparece no `thumbnail-prompt.md`.
- Commit, quando o dono disser "pode commitar". Arquivos: `assets/thumbnail_references/approved/*`, `config/knowledge/thumbnail_universe.yaml`, `src/application/services/daily_epic_prompt.py`, `tests/unit/test_daily_epic_prompt.py`, `origins.md`, `specs/014-thumbnail-padrao-do-canal/*` e o trecho `_auto_art` de `src/interfaces/cli/daily_commands.py`. Atenção: esse arquivo já tinha mudanças não commitadas da spec 012 (`--titulo-short`).

## Prompt de retomada
"Retome specs/014-thumbnail-padrao-do-canal/handoff.md: gerador da capa refeito com as 14 referências e o universo em YAML; falta o dono confirmar o armamento e validar uma geração real; commit só com 'pode commitar'."

## Adendo 2026-12-09 (armas, camuflagem, mapas, sem sangue)
- Feito: `thumbnail_universe.yaml` agora tem 5 variantes de arma (`armas`, ids A1–A5), `camuflagem` e `botas` por bioma, `equipamento`, `empunhadura`, `ambiente`, marcos de Gulbrand e Dagestan/Daguestão e "sangue ou ferimentos visíveis" em `proibido`. `daily_epic_prompt.py` ganhou `biome()` (inverno/deserto/mata) e `weapon_ids()`, e `pick_style` faz o rodízio da arma. `_auto_art` grava `arma` no ledger e no `thumbnail-prompt.md`.
- Verificado: 25 testes em `test_daily_epic_prompt.py`; 485 passaram no filtro "epic or daily or thumbnail"; o `ruff` não acusou nada. Prompts de exemplo gerados em memória: Everon (L2/T1/MCX Spear, MultiCam Alpine) e Texas (L1/T3/HK516 EOTech, Marpat Desert), sem "sangue" fora da lista de proibições.
- Pendente: conferir a grafia de Gulbrand e Dagestan; validar uma geração real no GPT/Gemini; commit só com "pode commitar" (de novo, só o trecho `_auto_art` do `daily_commands.py`, que ainda tem a mudança da spec 012 sem commit).
