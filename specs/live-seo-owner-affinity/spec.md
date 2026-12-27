# Restaurar SEO da preparacao da live (N2)

## Objetivo e criterios
Restaurar o nucleo aprovado pelo dono para as lives Arma Reforger do canal de referencia,
sem modificar outros perfis, derivados, Studio, credenciais ou aprovacao remota.
Evidencias: handoffs das specs 023 (20/12: 498/500, 30 tags), 024, 026 e 028
(21, 22 e 24/12: 497/500, 33 tags). A ordem posterior do dono restaura os termos
de afinidade; a regra estrita da spec 033 nao deve apagar o nucleo da live.

RF01: corpus portatil, independente da configuracao privada local, com Arma Reforger,
nicho gamer/tiro/milsim e jogos vizinhos exatamente aprovados. PvP e PvE como
afinidade de audiencia, nao como alegacao de modo jogado.
RF02: titulo <=100 bytes, descricao <=5000 bytes, tags minusculas deduplicadas
com custo YouTube <=500 e prioridade do nucleo; alvo 490-500 e >=30 se relevante.
Hashtags visiveis limitadas a 15, sem jogos vizinhos; descricao natural com jogo/modo/plataforma confirmados, ponte explicita para
outros jogos e links oficiais do canal; sem inventar contexto ou pesquisas.
RF03: pesquisa indisponivel continua marcada incompleta; nenhum credito vidIQ
ou chamada externa para testar. Sem publicar ou mudar guardas.

## Plano e tarefas
- T1 [feito]: conferir handoffs, regra strict_live e perda de tags de config local.
- T2 [feito]: politica de afinidade exata restrita ao canal Arma Reforger live
  em daily_research.py, sem tocar outros fluxos; veto a compostos nao autorizados.
- T3 [feito]: regressao offline pelo CLI real e pelo empacotamento local, prova
  do limite de tags, descricao e identidade, guardas negativos.
- T4 [verificacao independente pendente]: master revisa diff e confirma gates;
  nenhuma publicacao, commit ou push autorizados neste lote.


## Complemento: gate de preparo (ordem posterior)
RF04. Comparar quatro lives publicas reais do mesmo canal/jogo, excluindo a live
atual quando conhecida. Historico Analytics/API do inventario 25/12 tem data e
fonte, nao comprova as ultimas quatro atuais. Sem quatro atuais verificadas,
manter preparo INCOMPLETA.
RF05. Para contexto escasso, pergunta editorial segura baseada em modo/mapa
confirmado; sem alegar mapa, combate, resultado ou jogo diferente. Titulo
explicito do dono e titulo ja verificado da live ativa preservados. Pergunta
editorial nao vira tag de busca.
RF06. Status READY_FOR_REVIEW continua significando revisao local. A qualidade
do preparo tem estado independente COMPLETA/INCOMPLETA, motivos acionaveis,
arte verificada por hash e atestacao. Manter capa atual nao cria evidencia
de verificacao remota; conferir a atual ou anexar arte, sem bloquear live.
RF07. Releitura do pacote apos attach art para entregar a revisao real final.
Site/Instagram e Discord informado pelo dono (spec 023 D-03); nao afirmar
validade atual do convite sem verificacao. Sem alterar Studio/remoto.

T5 [feito]: comparacao com evidencia atual ou historica datada e perguntas.
T6 [feito]: gate editorial separado e releitura do pacote final.
T7 [parcial]: tres testes novos reais chamados isoladamente; testes CLI
e suite ampla aguardam janela sem live. Revisao independente pelo master.

### Hotfix CI #29 (precedência e evidência portátil)

A primeira linha segue a escolha explícita do dono: frase exata, título explícito,
cenário explícito e, somente sem cenário, fallback editorial gerado. Não alterar
a seleção do título, os limites, as tags ou as guardas de pesquisa/publicação.
O inventário privado de 25/12 é opcional; sua ausência num clone limpo deve
resultar em evidência indisponível e comparação histórica/incompleta, nunca
pesquisa atual fabricada. Quatro lives públicas próprias e concluídas, com
evidência de formato e pesquisa completa, podem satisfazer a comparação atual
independentemente do inventário. Testar o CSV real com linhas sintéticas
temporárias, não transportar o inventário privado ao repositório.
