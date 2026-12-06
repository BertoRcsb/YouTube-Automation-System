# Ritual semanal — vídeo da semana

Um vídeo por semana, publicado no domingo às 17h (horário de Brasília), com 20 a 25 minutos de um único arco de uma live.

## Durante a semana

- As lives seguem normais. `live finalizada` prepara e agenda 1 Short por live, no máximo 1 por dia.
- Para um Short específico, o dono continua usando `--trecho HH:MM:SS-HH:MM:SS`.

## Montagem (sexta ou sábado, na sessão)

1. **Escolher a live.** Ver as sessões da semana com `daily status` e a análise em cache (`media/analysis/<sha256>/`). Preferir a live com um arco claro: preparação, confronto e desfecho.
2. **Conferir por quadros.** Áudio alto não é combate: menu, tela de morte e arsenal pontuam alto. Olhar quadros dos trechos antes de fechar.
3. **Definir os trechos.** De 20 a 25 minutos em ordem cronológica, cortando deslocamento sem tensão. Escolher 8 a 15 s do melhor momento para a abertura.
4. **Preparar (local):**
   ```bash
   .venv/bin/python -m src.interfaces.cli.main daily 'preparar a gameplay' --session-id <sessão> --gameplay 00:12:10-00:19:40,00:23:05-00:38:20 --abertura 00:31:02-00:31:14
   ```
5. **Títulos.** Propor 3, na voz de quem viveu a cena, só com o que o vídeo mostra: primeira pessoa ou papel, o que estava em jogo, uma palavra em caixa alta, `| Arma Reforger` no fim, até 70 caracteres. O campo `title_niche_check` do candidato mostra o que falta.
6. **Capa.** Prompt no estilo aprovado (fonte pincelada, fogo, logos PS5 e ARMA REFORGER); o dono gera ou anexa com `anexar thumbnail`.
7. **Aplicar o título escolhido (local):** `python3.14 scripts/apply_editorial_review.py <sessão> <review.json>`.

## Publicação (ordem do dono)

```bash
.venv/bin/python -m src.interfaces.cli.main daily publicar --session-id <sessão> --candidate-id <id> --publish-at 2026-12-13T17:00
```

Depois de publicado, o resultado de `publicar` dos Shorts lista a tarefa "Vídeo relacionado" apontando para o vídeo da semana. Ela é feita à mão no Studio.

## Medição (segunda-feira)

```bash
.venv/bin/python -m src.interfaces.cli.main daily 'medir o canal'
```

Comparar com a base de 2026-12-06: vídeo longo 42 views de mediana, Short 175, 30 inscritos líquidos e 437 horas em 90 dias. Decidir sobre o teto de 1 Short por dia só com 28 dias de dados.
