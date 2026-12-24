# Handoff — spec 027 (pacote para outra máquina, 23/12 ~22h30 BRT)

## Feito

- Pasta do pacote: `work/pacote-outra-maquina-2026-12-23/` (fora do Git; `work/` é ignorado).
- Zip principal: `work/pacote-youtube-automation-2026-12-23.zip` (sha256 no arquivo `.sha256` ao lado).
- Zip de credenciais: `work/pacote-youtube-automation-SEGREDOS-2026-12-23.zip` (permissão 600):
  `client_secret.json`, `cookies.txt`, `.env` e um LEIA-ME. Nenhum token do cofre.
- Guia: `LEIA-PRIMEIRO.md` (13 seções). Apoio em `conhecimento/`: memória (42 notas e um arquivo único),
  skill cérebro, 8 subagentes, regras locais, tarefas agendadas, nota para o Codex.
- `repo/` do pacote: `storage/` sem vídeo, sem travas e sem `cookies.txt`; `config/channel.yaml`; perfil
  versionado com a alteração local; specs 019, 020, 022, 023, 024, 026 e 027; `CLAUDE.local.md`;
  `.claude/settings.local.json`; `scripts/_store_credential_set.py`.
- Só leitura no YouTube: `medir o canal` (2 vezes) e `inspect-video` de 22 vídeos. Nada escrito no canal nem
  no Instagram.

## Achados desta sessão

- **Medição parada de 20 a 23/12:** o `.env` tem `YOUTUBE_CREDENTIAL_SET=2`, e o projeto do Google desse
  conjunto (696651829883) não tem a YouTube Analytics API ligada (erro 403). Com
  `YOUTUBE_CREDENTIAL_SET=` vazio na linha de comando, `medir o canal` deu `MEDIDO` (31 janelas, 190
  observações). **O `.env` não foi alterado**: a rotina das 8h continua falhando até tirar a linha ou ligar a API.
- Semana 14–20/12: 1.307 views, 27,1 h, +3 inscritos. Semana 07–13/12: 3.114 views, 40,5 h, +4.
- A sessão `2026-12-19-1` continua em `LIVE_ACTIVE` e é a primeira que o `daily status` mostra.
- A live de 16/12 foi de Arma Reforger (3min36, `t22-GVfaml8`), não a de GT7 planejada na spec 013.
- O cofre desta máquina é um arquivo de texto (`PlaintextKeyring`).
- Views em 23/12 22h: 14/12 149; 15/12 74; 16/12 59; 19/12 38; 20/12 118; 21/12 30 + 7 + 14; 22/12 44;
  23/12 69. Shorts: `3O1Ft3PMZpI` 440; `vRIWCOEDVxM` 189; `qw_0UAfwabQ` 123; `_89W_nyCFa4` 93.

## Verificado

Conferência feita pelo subagente `verificador` em 23/12 ~22h15, com o script de verificação (só leitura):

- Os dois zips passam no teste de integridade; o zip principal tem 3.939 arquivos e abre inteiro numa pasta limpa.
- `storage/`: 3.812 arquivos elegíveis na origem, 3.812 no pacote.
- 23 arquivos obrigatórios presentes (guia, memória, perfil ativo, ledgers, sessões de 20, 21 e 23/12, specs).
- Zip principal: nenhum vídeo ou áudio, nenhum nome com `:`, nenhum arquivo com nome de credencial.
- Varredura de conteúdo por 9 padrões de segredo (chaves do Google, OpenAI, Anthropic e Meta, tokens OAuth,
  chave privada, cookies, senha em endereço): zero ocorrências. Busca por e-mail: zero.
- 50 JSON de amostra, os 6 ledgers e os 27 `daily.json` abrem sem erro.
- 6 arquivos-chave idênticos à origem (sha256).
- Zip de credenciais: exatamente 4 entradas, permissão 600.
- `git status` igual ao do começo, mais `specs/027-pacote-outra-maquina/`.
- O guia tem as 13 seções.

Não verificado: a instalação em outra máquina (não há outra máquina aqui); a restauração por cima de um clone
limpo; se o Codex lê bem o guia.

Depois da conferência os zips foram gerados de novo, só para incluir este handoff e um número corrigido no
guia; a integridade e a varredura foram repetidas.

## Pendente

- Dono: copiar os dois zips para a outra máquina. O de credenciais por pendrive ou canal privado.
- Dono: decidir se esta máquina continua. Se não, `systemctl --user disable --now reels-agendados.timer` e
  pausar as 4 tarefas `canal-*` do Hermes antes de ligar a nova.
- Dono: tirar `YOUTUBE_CREDENTIAL_SET=2` do `.env` desta máquina (ou ligar a Analytics API no projeto
  696651829883), se ela continuar em uso.
- Na outra máquina: instalação da seção 2 do guia; login refeito; leitor de cenas baixado de novo.
- Abertos de antes (sem mudança): sessões `2026-12-19-1`, `-22-1`, `-22-2`, `-22-3`; Reel `vRIWCOEDVxM`
  `REJECTED`; "vídeo relacionado" no Studio; Shorts agendados até 27/12.
- Nada commitado. Esta spec fica fora do Git, como as das lives.

## Rodada 2 (23/12 ~22h30): um arquivo só

- Ordem do dono: "coloca tudo neste arquivo mas não pare o serviço".
- Os dois zips viraram um: `work/pacote-youtube-automation-COMPLETO-2026-12-23.zip` (permissão 600, sha256 no
  `.sha256` ao lado). As credenciais em arquivo estão dentro dele, na pasta `segredos/`. Os dois zips
  anteriores foram apagados (eram saída desta mesma spec). Onde este handoff fala em "zip principal" e "zip de
  credenciais", vale agora o arquivo único.
- "Tudo" foi lido como: juntar o pacote de dados e as credenciais em arquivo. Continuam de fora os tokens do
  cofre, as gravações (15 GB) e o modelo do leitor de cenas. Interpretação do agente; o dono pode pedir mais.
- Nenhum serviço foi parado: `reels-agendados.timer` segue ativo e as 4 tarefas `canal-*` do Hermes seguem
  agendadas nesta máquina.
- Conferência repetida no arquivo único: integridade, 3.812 arquivos de `storage/`, credenciais só em
  `segredos/` (4 entradas), varredura de segredos no resto com zero ocorrências, sem vídeo, sem nome com `:`.
- O `.env` desta máquina continua com `YOUTUBE_CREDENTIAL_SET=2` (não alterado).

## Rodada 3 (23/12 ~22h45): segredos dentro, imagens fora

- Ordem do dono: "pode colocar os segredos os arquivos de video e imagens não".
- **Segredos:** o cofre do projeto (`~/.local/share/python_keyring/keyring_pass.cfg`, só o serviço
  `youtube-automation`, 14 nomes) entrou em `segredos/`, copiado inteiro, sem nenhum valor impresso. Isso
  substitui o limite das rodadas 1 e 2 ("nenhum token do cofre"): o dono autorizou com as palavras acima,
  depois de avisado duas vezes do risco. `segredos/` tem agora 5 arquivos.
- **Imagens:** todo `.jpg .jpeg .png .webp .gif .bmp .svg` saiu do pacote (capas das lives, folha de referência
  do GPNVG-18, capas preparadas, folhas de mercado, imagens da spec 026). O guia diz como recuperar cada uma.
- **Vídeos:** continuam de fora.
- Nenhum serviço parado. `.env` desta máquina não alterado.
- Não testado: abrir o cofre copiado em outra máquina.

## Prompt de retomada

"Retome specs/027-pacote-outra-maquina/handoff.md: arquivo único pronto em work/; falta o dono levar para a
outra máquina e decidir o destino desta. Nenhum serviço foi parado aqui."
