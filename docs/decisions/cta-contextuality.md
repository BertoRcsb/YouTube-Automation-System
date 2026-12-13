# CTA do banco x gate de contextualidade — RESOLVIDO

## O problema

O banco em `config/knowledge/shorts_editorial.yaml` tem 32 frases escritas pelo
dono do canal. Medição inicial: **66,7% dos shorts ficavam sem CTA**, e numa
cena típica de combate **nenhuma das 32 passava** no gate de publicação.

Duas causas independentes, ambas no código, não nas frases:

**1. Detector de ação duplicado e divergente.** Existiam duas funções
`_cta_action_categories` — uma em `short_composition` (validava o banco) e
outra em `live_shorts_pipeline` (barrava a publicação). A primeira conhecia a
categoria `decision`, a segunda não. O banco era validado por um critério e
publicado por outro.

**2. Vocabulário incompleto.** O gate só reconhecia `comente`, `curta`,
`inscreva`, e `entre|venha|jogue` combinados com `servidor|j4ckass|comunidade`.
As frases do canal usam `vem`, `chega`, `veja`, `assista`, `confira`,
`avançaria` — verbos legítimos que o detector nunca aprendeu. "Venha
acompanhar as lives" falhava porque "lives" não era destino reconhecido;
"Venha para a comunidade J4CKASS" falhava por contar **duas** categorias
(`server` + `community`) para o que é uma única ação.

## O que foi feito

**Detector unificado.** A função canônica vive em `short_composition`;
`live_shorts_pipeline` importa (não replica). A duplicata foi removida.

**Vocabulário completado**, sem afrouxar a regra. O gate continua exigindo
exatamente uma ação primária mais referência à cena; apenas passou a
reconhecer:
- `vem`, `chega` como chamada de servidor
- `veja`, `assista`, `confira` como chamada de vídeo (`watch`)
- condicionais (`avançaria`, `esperaria`, …) como decisão de cena
- `tropa` como grupo, `live`/`lives` como destino
- `server` e `community` colapsados: "Venha para a comunidade J4CKASS" é uma
  ação só, não duas

**Slot `{topic}` nas 32 frases.** O banco guarda modelos; `select_cta`
preenche com a cena do candidato antes de filtrar e devolve o texto final.
`_cta_topic` fornece "esse combate", "essa tensão", "esse tiro", "essa
resenha" ou "essa ação". A intenção e a voz de cada frase foram preservadas —
só ganharam a referência que o gate exige.

Exemplo: `"Chega junto no J4CKASS."` → `"Curtiu {topic}? Chega junto no
J4CKASS."` → publicado como `"Curtiu esse combate? Chega junto no J4CKASS."`

## Resultado medido

| | antes | depois |
|---|---|---|
| CTAs disponíveis numa cena de combate | 0 de 32 | 32 de 32 |
| Taxa de UNAVAILABLE (30 candidatos) | 66,7% | 0% |
| Selecionadas e rejeitadas pelo gate | — | 0 |

Verificado em 160 combinações (32 frases × 5 tópicos × cenas correspondentes).

## Travas contra regressão

- `tests/unit/test_cta_selector_agrees_with_gate.py` — o selecionador e o gate
  não podem divergir. Uma tentativa anterior de isentar grupos "universais"
  dentro de `select_cta` fez 12/12 das escolhas serem rejeitadas depois, no
  finalize; o teste impede que isso volte.
- `tests/unit/test_cta_selection.py` — asserções diretas (sem `if x is not
  None`), mais um teste de taxa de sucesso sobre candidatos realistas.
