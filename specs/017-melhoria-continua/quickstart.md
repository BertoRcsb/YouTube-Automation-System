# Quickstart — spec 017 (valerá quando os lotes estiverem prontos)

Comando base `<py>`: `.venv/bin/python -m src.interfaces.cli.main`.

```bash
<py> daily 'auditar as capas'                 # só leitura: classifica as capas do canal
<py> daily 'preparar capas' --quantidade 5    # local: gera pelo Codex, guarda a capa antiga
<py> daily 'aplicar capas'                    # escreve: só os pacotes preparados
<py> daily 'medir o canal'                    # só leitura
<py> daily 'medir redes'                      # só leitura
<py> daily 'melhorar o canal' --sombra        # prepara e relata, não aplica
<py> daily 'autorizar melhoria contínua'      # só o dono, interativo
<py> daily 'pausar melhoria contínua'         # desliga na hora
```
Relatórios: `storage/improvement/reports/AAAA-MM-DD.md`.
