---
name: aprendizado-experimentos
description: Ciclo de aprendizado do canal (spec 017) — cada troca aplicada (capa, título, descrição, tags) vira experimento "7 dias antes × 7 dias depois" com o canal inteiro como controle; a regra 10%/5% decide promover, observar ou desfazer. Use quando perguntarem o que funcionou, ao ler o relatório diário ou ao revisar padrões aprendidos.
---

# Aprendizado por experimentos

Contrato: `origins.md` ("Melhoria contínua" e "Aprendizado e limpeza"). Código: `src/application/services/learning/experiment_loop.py`, `experiments.py`, `learned_patterns.py`.

1. **Abrir:** toda troca verificada no canal (`aplicar capas`, `aplicar otimização do vídeo`) abre um experimento em `storage/learning/seo_packaging.json` com a linha de base dos 7 dias anteriores do vídeo e do canal.
2. **Fechar:** a rotina `melhorar o canal` fecha os experimentos vencidos com os 7 dias seguintes. O canal inteiro é o controle (se tudo subiu, a troca não leva o crédito).
3. **Decidir:** `promote` (≥ 10% sem piora crítica > 5%), `rollback` (piora crítica: a CLI lista para desfazer; a capa antiga está guardada), `keep_observing` ou `inconclusive`. Dado ausente nunca vira zero.
4. **Aprender:** só depois da 3ª promoção do mesmo padrão ele vira base em `config/knowledge/learned_patterns.yaml`. Um sucesso isolado é observação, não regra.

Regras: 1 troca de título por vídeo; 28 dias de descanso por vídeo; o GPNVG-18 da capa é o do Gemini e nunca é "experimentado" por outro modelo. Nada é desfeito sem ordem do dono ou ordem permanente.

## Lições do Hermes
- Coleta parcial (janelas pendentes) torna frágil qualquer comparação entre períodos; rode a medição de novo antes de concluir.
- Alta do canal inteiro não é crédito de uma troca; só o controle do canal separa as duas coisas.
- Baseline com 1 a 4 views é sinal fraco; não declare vitória nem derrota com ele.
- Sem CTR, o efeito de uma capa só aparece em views; ative a Reporting API para medir de verdade.
- Padrões de mercado são candidatos; só viram base após 3 promoções no nosso canal.
- Veredito só com 14 dias e 50 views; antes disso o relatório diz "sem amostra".
- O placar muda de um dia para o outro com coleta parcial; compare sempre a mesma data de referência.
- Queda na mediana de Shorts de coorte recente pode ser só janela imatura; confirme com a coleta completa antes de agir.
- Erro 403 "Analytics API has not been used" bloqueia toda a medição; ative a API no projeto Google antes de qualquer análise.
- Veredito previsto que passa da data sem medição continua "sem amostra"; não trate como neutro.
