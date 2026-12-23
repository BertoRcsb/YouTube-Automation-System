# Spec 025 — agendador dos Reels (22/12, N2 leve, ordem do dono "Sim, ligar")

Por quê: o Reel de 21/12 19h não saiu; nada rodava `publicar nas redes` depois do horário.
O quê: timer systemd do usuário (`reels-agendados.timer`, 5 min) → `scripts/reels_agendados.sh`.
Só envia itens já agendados (revisão vazia); não agenda Reel novo e não chama rede sem item vencido.
Pronto quando: timer ativo e o comando rodando no ambiente do systemd.
Limite: só com o computador ligado e o WSL aberto; atrasados saem quando voltar.
Desligar: `systemctl --user disable --now reels-agendados.timer`.

## Nova tentativa (2026-12-23)

Envio do Instagram interrompido ou recusado é tentado de novo sozinho: até 3 tentativas em 6 horas, só para itens
liberados depois desta regra (`released_at`). `UNCERTAIN` e TikTok nunca são repetidos sem ordem.
