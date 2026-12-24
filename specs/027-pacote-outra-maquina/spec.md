# Spec 027 — pacote de handoff para outra máquina (23/12, N2)

## Spec

- **O quê:** pacote portátil com os dados que não estão no Git, o conhecimento acumulado e um guia de
  instalação, para o dono operar o canal em outro notebook com o Codex.
- **Por quê:** `storage/`, o perfil ativo, as specs das lives e a memória do agente vivem só nesta máquina.
  Sem eles a outra máquina recomeça do zero e repete os erros.
- **Para quem:** o agente da outra máquina (Codex) e o dono.
- **Pronto quando:**
  1. existe `work/pacote-youtube-automation-2026-12-23.zip`, sem segredo e sem vídeo;
  2. existe `work/pacote-youtube-automation-SEGREDOS-2026-12-23.zip`, só com os 3 arquivos de credencial;
  3. `LEIA-PRIMEIRO.md` cobre instalação, estado do canal, ficha das últimas lives, receita das 3 últimas,
     acertos, erros, preferências do dono, armadilhas, travas e o prompt para o Codex;
  4. o zip principal passa na varredura de segredos e abre inteiro numa pasta limpa;
  5. `handoff.md` desta spec gravado.
- **Restrições:** nenhuma escrita no YouTube nem no Instagram; sem vidIQ; sem commit e sem push; `storage/`
  só é copiado; nenhum valor de segredo no chat.

## Decisões do dono (23/12)

- Vídeos brutos (15 GB) ficam de fora.
- Credenciais: "manda tudo". Limite aplicado: vão os arquivos que já existem em disco
  (`client_secret.json`, `cookies.txt`, `.env`); os tokens do cofre não são extraídos (`origins.md`, seção
  "Autoridade e precedência": ordem do dono não desliga a proteção de segredos; o comando `secrets` não exporta).
- Máquina atual: ainda não sabe. O guia traz os dois caminhos.
- Agente da outra máquina: Codex.
- Rodada 2: um arquivo só, sem parar nenhum serviço desta máquina.
- Rodada 3: os segredos do cofre entram no arquivo; vídeos e imagens ficam de fora.

## Plano

1. Coleta, só leitura: `medir o canal`, `inspect-video` das lives e dos Shorts, três exploradores com a ficha
   de cada live, leitura da pesquisa de mercado, dos relatórios e da memória.
2. Escrever `LEIA-PRIMEIRO.md` e os arquivos de `conhecimento/`.
3. Montar a pasta e os dois zips com um script que só copia.
4. Verificar (integridade, contagem, varredura de segredos) e gravar o handoff.

## Tarefas

- [x] T1 Medir o canal e ler as views de cada live e Short.
- [x] T2 [P] Ficha das lives de 14, 15 e 16/12.
- [x] T3 [P] Ficha das lives de 19 e 20/12.
- [x] T4 [P] Ficha das lives de 21, 22 e 23/12.
- [x] T5 Ler pesquisa de mercado, relatórios e memória.
- [x] T6 Escrever `LEIA-PRIMEIRO.md`, `COMO-O-CODEX-USA-ISTO.md`, `hermes-tarefas.md`, `LEIA-ME-SEGREDOS.md`.
- [x] T7 Copiar dados e conhecimento para `work/pacote-outra-maquina-2026-12-23/`.
- [x] T8 Gerar os dois zips e o manifesto.
- [x] T9 Verificar o pacote.
- [x] T10 Gravar este handoff.
