# Capas de live aprovadas pelo dono (2026-12-09)

Base de estudo do gerador de prompt da capa de live (spec 014). Estas imagens são
referência de **composição, texto e marca**; o conteúdo da cena (escala, inimigo,
operador, armamento) segue `config/knowledge/thumbnail_universe.yaml`.
Não são enviadas como imagem de referência ao provider (o pipeline só usa
`assets/thumbnail_references/epic_*.png`).

Nome do arquivo: `NN_<mapa>_<layout>_<tipografia>_<gancho>.webp`.

| Arquivo | Layout | Tipografia | O que vale copiar |
|---|---|---|---|
| 01_anizay_L1_T1_esquadrao_volta | L1 | T1 | abertura pequena + mapa enorme + AO VIVO; operador de perfil apoiado em muro de pedra, vila ao fundo |
| 02_everon_neve_L1_T1_esquadrao_volta | L1 | T1 | mesma gramática no inverno: igreja e vila nevadas, muro com gelo, neve no equipamento |
| 03_fronteira_L1_T2_pilula_ao_vivo | L1 | T2 | texto limpo, pílula vermelha "• AO VIVO", cerca da fronteira em perspectiva |
| 04_fronteira_L1_T3_concreto | L1 | T3 | letras 3D de concreto rachado integradas ao terreno, hora dourada |
| 05_fronteira_L2_T3_combate_na_fronteira | L2 | T3 | operador à esquerda sobre rocha, texto em placa de metal, esquadrão e blindado na estrada |
| 06_fronteira_L2_T3_jatos | L2 | T3 | igual à 05 com caças soltando flares: escala no céu |
| 07_fronteira_L3_T1_quem_segura | L3 | T1 | operador no centro caminhando, texto dividido nos dois lados, blindados e torre |
| 08_texas_L3_T2_mapa | L3 | T2 | rótulo "MAPA" entre fios, nome do mapa em duas linhas, blindados e fumaça |
| 09_varios_pontos_L4_T5_circulo | L4 | T5 | close de perfil + círculo vermelho na explosão, texto com contorno grosso no topo |
| 10_anizay_L1_T1_noite_chuva | L1 | T1 | noite chuvosa, caminhão com faróis no meio, esquadrão em movimento |
| 11_everon_neve_L1_T1_campanha_recomeca | L1 | T1 | inverno, vila ao fundo, companheiro ao lado, etiqueta "SERVIDOR" discreta |
| 12_kolguyev_L1_T1_o_que_nos_espera | L1 | T1 | pergunta como principal, tundra nevada, ruína ao fundo |
| 13_texas_L1_T2_mapa_ruinas | L1 | T2 | campo destruído, fumaça preta, prédios em ruína |
| 14_everon_neve_L5_T4_vila_quieta | L5 | T4 | caminhão enquadrando a esquerda, operador sinalizando, esquadrão agachado, estêncil |

## Gramática comum
- Barra de marca pequena no topo à esquerda: PlayStation + "PS5" | traço fino | ARMA REFORGER.
- Assinatura pequena no rodapé: "BERTO RCSB PLAYS | J4CKASS".
- Texto em três níveis: abertura pequena, principal enorme (1–2 palavras), "AO VIVO".
- Só branco ou a cor do material da letra; nunca gradiente, multicor ou respingo vermelho.
- Cena em três camadas com uma história: apoio na frente, ação no meio, marco do mapa ao fundo.
