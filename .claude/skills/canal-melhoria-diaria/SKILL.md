---
name: canal-melhoria-diaria
description: Rotina diária de melhoria contínua do canal (YouTube e Instagram): medir, auditar capas, gerar capas pelo Codex, aplicar dentro da ordem permanente e aprender com os dados. Use quando a pessoa pedir "melhorar o canal", "auditar as capas", "preparar capas", "aplicar capas", "autorizar melhoria contínua" ou quando uma tarefa agendada rodar a rotina. Spec 017.
---

# Melhoria contínua do canal (spec 017)

Contrato: `origins.md`, seção "Melhoria contínua (spec 017)". Comando base `<py>`:
`.venv/bin/python -m src.interfaces.cli.main` (Windows: `.venv\Scripts\python.exe -m ...`).

## Regra de ouro
Os agentes **nunca** falam com o YouTube nem com o Instagram. Só rodam as ordens abaixo; quem
escreve é a CLI, com ordem no `OrderLedger`, snapshot e leitura de volta. Nenhuma ordem mexe em
visibilidade, exclusão, comentários, banner, trailer ou Reel já publicado.

## Ordens
| Ordem | Escreve no canal? |
|---|---|
| `<py> daily 'medir o canal'` | Não (só leitura) |
| `<py> daily 'auditar as capas'` | Não (só leitura; grava `storage/channel_inventory/`) |
| `<py> daily 'preparar capas' --quantidade 5` | Não (gera pelo Codex e grava pacotes locais) |
| `<py> daily 'aplicar capas'` | **Sim**, só os pacotes de capa preparados. Só com a frase do dono na mensagem atual |
| `<py> daily 'melhorar o canal' --sombra` | Não (mede, audita, prepara e relata) |
| `<py> daily 'melhorar o canal'` | **Sim**, só dentro da ordem permanente e dos limites |
| `<py> daily 'autorizar melhoria contínua'` | Não (grava a ordem permanente). Só com a frase do dono; leia os limites em voz alta e peça o "posso gravar?" antes de usar `--confirmo-limites` |
| `<py> daily 'pausar melhoria contínua'` | Não (desliga a ordem permanente) |

## Rotina diária (tarefa agendada ou "melhorar o canal")
1. `melhorar o canal` (a CLI decide sozinha: sem ordem permanente ativa, ordem pausada ou nos
   3 primeiros dias, ela roda em **SOMBRA** e só relata).
   A rotina roda, nesta ordem: medir → fechar experimentos vencidos (`experimentos`) → estudar o
   mercado (`mercado`: outliers do nicho e capas deles) → auditar e preparar capas → aplicar (só
   com a ordem permanente) e abrir um experimento por capa aplicada → `seo_candidatos` (os piores
   da coorte).
2. Leia o relatório `storage/improvement/reports/AAAA-MM-DD.md` e resuma para o dono: o que mediu,
   experimentos fechados (promover, observar, desfazer), o que o mercado mostrou, quais capas
   foram preparadas, o que foi aplicado, o que ficou recusado e por quê, e os candidatos de SEO.
   Veredito "desfazer" só é relatado: a troca de volta pede a ordem do dono.
3. Título, descrição e tags de vídeo publicado: `preparar otimização do vídeo <id>` (local) para os
   candidatos de `seo_candidatos`; `aplicar otimização do vídeo <id>` só com a frase do dono.
   Nunca trocar o título do mesmo vídeo mais de uma vez; 28 dias de descanso entre mudanças.
4. Vídeo em "Testar e comparar" do Studio não aparece na API: o dono lista os IDs em
   `storage/channel_inventory/hold.json` (`{"video_ids": ["..."]}`) e a rotina não toca neles.

## Aprendizado (o que registrar, em português, sem datas nem logs)
- Mudança aplicada vira experimento em `storage/learning/seo_packaging.json`; a mesma idade é lida
  de novo depois. A regra é a de `origins.md`: 10% de ganho sem piora crítica acima de 5%.
- Padrão que vence entra em `config/knowledge/learned_patterns.yaml` (`status: baseline`).
  Um sucesso isolado é observação, não regra.
- Capas: o gerador é o Codex CLI (`codex exec` com `image_gen`, sem chave de API). Se o filtro de
  segurança recusar a cena, a CLI já tenta o próximo provider e registra o motivo.

## Dinheiro e limites
- Capas pelo Codex não têm custo de API (usam a assinatura do ChatGPT).
- vidIQ: teto de 2.000 créditos por mês e 70 por dia, contados em `storage/vidiq/credits.json`.
  Acabou o teto, a rotina segue sem vidIQ.
- Tokens e chaves nunca passam pelo chat.
