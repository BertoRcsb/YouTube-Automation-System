# Pós-live com Shorts de combate, cortes de melhores momentos e publicação programada

A regra passa a ser **pelo menos três Shorts distintos por live, escolhidos pelo que acontece na tela e no áudio**. Um tiro disparado, uma troca de tiros, o jogador recebendo fogo ou um inimigo caindo podem sustentar um Short. Uma brincadeira entre amigos pode completar a seleção quando faltar combate. Para os cortes, o objetivo é contar um episódio ou reunir os melhores momentos em **4 a 15 minutos**.

## 1. Corrigir o que deu errado nesta execução

A live da fronteira teve **1h34min40s**. O sistema extraiu 100 quadros para a análise geral, a transcrição falhou e os cinco Shorts gerados tinham **exatamente 30 segundos**. Todos começavam entre **01:32 e 18:37**. Isso deixa mais de 75 minutos da live sem representação na seleção de Shorts. Os três cortes duravam entre 9min45s e 10min porque o código usa um teto de 600 segundos. Os títulos saíram como “atividade registrada”. Os arquivos existem, mas esses resultados, sozinhos, não comprovam que os melhores combates foram escolhidos. [Registro da sessão](~/Projects/YouTube-Automation-System/storage/live_sessions/2026-12-02-2/daily.json) · [Seleção de momentos](~/Projects/YouTube-Automation-System/src/application/services/daily_media.py:1121)

- **Aproveitar o trabalho pronto.** Revisar individualmente os cinco Shorts, três cortes e uma gameplay já renderizados. Para cada arquivo, registrar o acontecimento, o segundo em que começa, o desfecho e a decisão de aproveitar, ajustar ou substituir.
- **Usar o replay local para cobrir as lacunas.** A gravação completa já foi baixada com imagem e som. Percorrer as partes ainda pouco representadas para localizar combates melhores e comparar com os cinco candidatos iniciais. Renderizar novamente apenas o que mudar.
- **Corrigir a falha de áudio com um arquivo curto.** Reproduzir o erro `metadata_errors` em um Short, localizar a chamada incompatível e validar a transcrição de uma fala audível com marcação de tempo. Se a integração continuar falhando, decodificar o áudio com FFmpeg e fornecê-lo diretamente ao transcritor. O sistema deve distinguir **falha técnica**, **trecho sem fala** e **fala transcrita**. A revisão visual e sonora dos combates pode avançar nas três situações.

## 2. Selecionar pelo acontecimento e deixar o acontecimento definir a duração

| Formato | Regra de seleção | Entrega |
|---|---|---|
| **Short de combate** | Procurar mira em contexto de confronto, disparos, impactos, reação ao fogo recebido e queda visível de adversário. Conferir a sequência em movimento e ouvir o áudio. | Um episódio compreensível na vertical, de alguns segundos até **3 minutos**, começando perto da ação e terminando após a consequência. |
| **Short de humor** | Quando faltar combate para completar o lote, procurar uma brincadeira real entre amigos. Ouvir a preparação, a fala ou ação engraçada e a reação. | Preservar o contexto mínimo para que alguém de fora do grupo entenda a graça. |
| **Corte** | Escolher um confronto com progressão ou montar vários momentos fortes da live. Cortar esperas, menus e deslocamentos quando não contribuírem para a cena. | Vídeo horizontal de **4 a 15 minutos**. Em montagens, guardar os intervalos originais e os tempos correspondentes no vídeo final. |
| **Gameplay** | Revisar a compilação já existente como peça própria. Conferir se ela entrega uma experiência mais ampla e se tem conteúdo distinto dos cortes. | Análise, título, descrição e identificação de **GAMEPLAY** próprios. A regra de três vale para os Shorts de cada live. |

A busca terá duas passagens. A primeira percorre toda a duração e usa mudanças de imagem, sons impulsivos e falas para localizar janelas promissoras. A segunda examina cada janela em movimento, incluindo os segundos anteriores e posteriores. Isso permite distinguir, por exemplo, **tiros ouvidos ao longe** de **Berto disparando**, ou **um jogador desaparecendo atrás de cobertura** de **uma queda visível**. O título só pode afirmar o que essa revisão sustenta.

A seleção deve eliminar duplicatas do mesmo confronto e conferir se o enquadramento vertical preserva a ação. Os limites de duração precisam ser atualizados em conjunto na seleção, na entrada de trechos manuais, na renderização e na validação final. Se a primeira busca encontrar menos de três Shorts, ampliar a busca no replay e depois avaliar o humor. Se a live inteira ainda não oferecer três cenas aproveitáveis, registrar o saldo e entregar os itens válidos. Uma ocorrência assim não paralisa outras lives.

## 3. Fazer o SEO e a capa de cada vídeo

1. **Identificar a origem.** Vincular cada arquivo à live, ao intervalo ou à lista de intervalos de origem e, quando existir, ao ID que o vídeo já tem no canal. Nos quatro antigos, conferir primeiro os três cortes `-W41n0GCF80`, `QMTLs0qSTpQ`, `id6SVlHs33U` e a gameplay `c3sNmLHYxn8`. São correspondências encontradas no histórico. A consulta autenticada deve confirmar identidade, visibilidade e agenda atuais.
2. **Analisar o arquivo final individualmente.** Assistir ao Short, corte ou gameplay no formato que o público verá. Registrar o que prende a atenção, o que se ouve e quando ocorre o desfecho. Para vídeos antigos, usar o arquivo local correspondente ou baixar o vídeo do próprio canal quando faltar. Um arquivo ausente afeta somente aquele item.
3. **Estudar o SEO por formato.** Combinar o acontecimento comprovado com termos usados pelo público, histórico do canal, referências brasileiras e internacionais e Analytics quando disponível. A pesquisa do jogo pode ser compartilhada entre vídeos da mesma live. A escolha do gancho, do título, da abertura da descrição e das tags é individual.
4. **Escrever para quem vai assistir.** Abrir a descrição com o acontecimento daquele vídeo, situá-lo no jogo, plataforma e mapa confirmados e incluir o link da live de origem. Nos cortes e gameplays, usar capítulos pelos tempos do **vídeo editado**. Aproveitar até **5.000 bytes de descrição** e **500 caracteres de tags** com informações pertinentes. Rejeitar títulos provisórios como “atividade registrada”.
5. **Usar a thumbnail exata da live de origem.** Aplicar somente uma pequena identificação legível com **SHORT**, **CORTE** ou **GAMEPLAY**, conforme sua instrução mais recente. Se houver selo “AO VIVO”, usar aquele espaço para a identificação do derivado. Conferir a leitura em tamanho de celular e preservar personagem, título principal, logos e assinatura. Cada vídeo antigo recebe a arte da noite da qual ele realmente saiu.

## 4. Subir, programar e retomar por vídeo

- **Vídeos novos:** preparar localmente o arquivo e seu pacote de revisão. Na execução autorizada, subir como **privado**, guardar imediatamente o ID devolvido e conferir processamento, duração e formato. Aplicar SEO e capa nesse mesmo ID e então programar.
- **Vídeos já no canal:** trabalhar no ID existente. Guardar os valores anteriores, aplicar as mudanças verificadas e respeitar um agendamento futuro que já esteja correto. Conferir duplicatas pelo histórico da sessão antes de qualquer upload.
- **Agenda:** usar os próximos horários livres em Brasília. Shorts às **12h e 20h**, cortes às **17h** a partir do dia seguinte à live e gameplay às **17h** a partir do segundo dia. Consultar o que já está agendado, inclusive de sessões anteriores, e distribuir cortes e gameplays que disputem o mesmo horário. [Configuração da agenda](~/Projects/YouTube-Automation-System/config/knowledge/publication_schedule.yaml)
- **Recuperação:** salvar o progresso após análise, render, upload, aplicação de SEO e agendamento. Se uma chamada expirar depois de um upload, reconciliar o ID antes de tentar novamente. Se a capa de um Short for recusada, guardar a arte e o link do Studio, registrar essa pendência e verificar o restante do agendamento. Se um vídeo tiver erro, continuar os demais.

## 5. Como comprovar que a correção funcionou

A primeira validação será na **live da fronteira**, usando a mídia já disponível. Para os Shorts selecionados, o relatório deverá informar o intervalo no replay, a duração final e uma frase factual que explique por que aquele momento merece o corte. Os casos de verificação incluem combate sem diálogo, tiro fora de quadro, brincadeira com reação, dois candidatos do mesmo confronto e uma live com menos de três momentos comprovados.

Para cada corte, conferir a duração final de 4 a 15 minutos, áudio, continuidade e capítulos. Para a publicação, verificar um upload novo, um vídeo privado existente, um horário ocupado e uma retomada após interrupção. O critério de sucesso da retomada é manter **um único ID por vídeo**.

**Entrega final:** uma linha por vídeo com formato, live de origem, cena escolhida, título aplicado, link, horário em Brasília e situação da capa. “Programado” exige confirmação da API do YouTube. O Cérebro organiza as tarefas e o registro de retomada, e o YouTubeMaxOptimizer orienta a análise editorial individual. Esta etapa entrega o plano; downloads, alterações de código e publicações pertencem à execução.
