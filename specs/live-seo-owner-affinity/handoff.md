# Handoff SEO

Base: a71056c. Mudancas: src/application/services/daily_research.py,
tests/unit/test_live_preparation_learning.py e tests/integration/test_public_seo_metadata.py.
Perfil local e Studio intocados. Nao ha dados de canal privado nem credenciais.

Verificado: Ruff/format/diff --check PASS. CLI real em namespace sem rede,
HOME/STORAGE/TMP temporarios, provider disabled, perfil versionado: 36 tags,
500/500 custo, descricao 4854/5000 bytes, titulo 63/100; termos de afinidade
e links presentes; pesquisa incompleta declarada, nenhum custo vidIQ.
Focal final: 12 PASS, 1 skip preexistente (auditoria privada exige opt-in local; nao executada).
A execucao real YouTube/VidIQ/Studio continua NOT_RUN por escopo.
O corpus de audiencia nao afirma volume atual nem prova performance; aponte
jogos vizinhos como referencias. Descricao longa usa detalhes reais disponiveis. Hashtags visiveis maximo 15, sem jogos vizinhos. Campanha no titulo e termos factuais reservados; perfil compativel com plataforma e modo.

Retomada: revisar diff desta spec, rodar gates obrigatorios na candidata exata
e aguardar autorizacoes separadas de commit/push/remoto.


## Complemento gate de preparo
Arquivos adicionais: daily_title.py, learning/live_preparation.py,
daily_workflow.py (prepare/_live_package), daily_commands.py (resultado prepare).
Todos Ruff/format/diff-check PASS. Tres novos testes reais chamados diretamente
em namespace de rede isolado e armazenamento temporario: comparacao historica
4 IDs reais (7LexwyMFI2c, SxhdTbEgWfw, wlrtNq1qjnM, wASjw5O2hfw),
pergunta segura para contexto escasso e anexo de JPEG real com hash/atestacao;
3 PASS. Cli de capa refeito escrito mas NOT_RUN nesta rodada devido live ativa.
Nao reutilizar recibo antigo como prova nova. Nenhuma credencial/API, commit ou push.
Se perfil/contexto nao permitem texto factual longo, gate INCOMPLETA e pacote
provisorio permanece revisavel. Confirmacao remota de capa atual nao tem
contrato explicito existente; ausencia de evidencia nao bloqueia live.

## Attach standalone e rastreabilidade
Previews e status lidos do pacote final apenas quando arte live valida foi anexada.
Arte rejeitada preserva pacote anterior e nao retorna preview de sucesso. Recibo
de aprendizado inclui comparacao datada, estado de preparo/motivos e arte verificada,
vinculados ao SHA exato do pacote; nao equivale a verificacao remota.
Teste leve real (JPEG valido, rejeitado, pacote e recibo) PASS; Ruff/format/diff PASS.

### Hotfix CI #29

Base 508f1636e56c532c3595247b84aa4bd31c375bb8. Git archive limpo, sem
inventário privado: RED duas falhas exatas (cenário e histórico), 0,60 s.
GREEN no mesmo checkout após espelhar os três arquivos corrigidos: 72
passaram, 1 skip preexistente da auditoria privada opt-in, 89,25 s.
Inclui entrada CLI local; HOME/storage temporários, rede isolada, dotenv
desativado, sem credenciais. Não se alterou o leitor de inventário, pois já
retorna indisponível corretamente. Incluídos testes de precedência explícita,
ordem/deduplicação/filtros do CSV, ausência do histórico e evidência atual.
CI Windows e suíte integral não executadas neste hotfix local.
