# Ritual semanal — dois vídeos por semana

Dois vídeos por semana, de até 30 minutos, **quarta** e **sábado** (escolha do dono em 2026-12-07). A quarta junta os melhores momentos das lives de domingo, segunda e terça; o sábado, os de quarta, quinta e sexta. Sugestão de horário: quarta às 18h e sábado às 17h. Seus dias mais fortes de views foram domingo, sábado e sexta (a quarta é mais fraca), e entre os 34 canais regulares da pesquisa não há dia dominante: depois de 4 semanas, `medir o canal` confirma ou troca.

## Durante a semana

- Faça as lives normalmente e, ao terminar cada uma, rode `daily 'live finalizada'`: ela baixa o VOD, analisa (a análise fica em cache para o vídeo da semana) e agenda o Short do dia. Antes de rodar, confira `daily status`: use `--so-encerrar` só se já houver Short agendado para aquele dia.
- Para um Short escolhido por você, continue usando `--trecho HH:MM:SS-HH:MM:SS`.

## Montagem (véspera de cada publicação)

1. **Escolher o fio.** Veja as sessões da semana (`daily status`) e escolha 1 live com arco claro (preparação, confronto e desfecho) ou 2 a 3 lives da mesma campanha. O áudio sozinho engana (menu e tela de morte pontuam alto): confira os trechos por quadros antes de fechar.
2. **Montar, local, sem escrever no canal.**
   - Um arco de uma live (abertura de 8 a 15 s no melhor momento):
     ```bash
     .venv/bin/python -m src.interfaces.cli.main daily 'preparar a gameplay' --session-id <sessão> \
       --gameplay 00:12:10-00:19:40,00:23:05-00:38:20 --abertura 00:31:02-00:31:14
     ```
   - Melhores trechos de várias lives, em ordem cronológica:
     ```bash
     .venv/bin/python -m src.interfaces.cli.main daily 'preparar a gameplay gigante' \
       --partes <sessão1>,<sessão2>,<sessão3> --alvo-min 30 --foco combate
     ```
3. **Títulos.** Proponho 3, na voz de quem viveu a cena, só com o que o vídeo mostra: primeira pessoa ou papel, o que estava em jogo, uma palavra em caixa alta, `| Arma Reforger` no fim, até 70 caracteres. O campo `title_niche_check` do candidato mostra o que falta.
4. **Capa** no estilo que você aprovou em 2026-12-06: composição séria e fotorrealista, letras integradas à cena, paleta contida, poucas partículas, logos PS5 e ARMA REFORGER e a faixa do servidor (grafia da faixa soletrada letra por letra no prompt). Você gera ou anexa com `anexar thumbnail`.
5. **Aplicar o título escolhido (local):** `python3.14 scripts/apply_editorial_review.py <sessão> <review.json>`.

## Publicação (ordem do dono)

```bash
.venv/bin/python -m src.interfaces.cli.main daily publicar --session-id <sessão> \
  --candidate-id <id> --publish-at 2026-12-09T18:00
```

Depois de publicado, o resultado de `publicar` dos Shorts lista a tarefa "Vídeo relacionado" apontando para o vídeo mais recente; ela é feita à mão no Studio.

## Medição (segunda-feira)

```bash
.venv/bin/python -m src.interfaces.cli.main daily 'medir o canal'
```

Base de 2026-12-06: vídeo longo com mediana de 42 views, Short 175, 30 inscritos líquidos e 437 horas em 90 dias. O teto de 1 Short por dia e os dias de publicação só mudam com 4 semanas de dados.
