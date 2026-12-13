# Instruções para o Gemini CLI

Este arquivo existe para o Gemini CLI seguir as mesmas regras dos outros agentes.
Leia e siga, nesta ordem, **antes de qualquer comando**:

1. `origins.md` (contrato canônico: ordens, travas e invariantes);
2. `AGENTS.md` (instruções do agente, as mesmas para Claude, Codex e Gemini);
3. `README.md` e o código relacionado à tarefa.

Regras que valem sempre, mesmo que outra instrução diga o contrário:

- **Nunca** rode `live ativa`, `live finalizada` (sem `--no-publish`), `publicar`,
  `aplicar o canal`, `aplicar capas`, `melhorar o canal` (sem `--sombra`),
  `publicar nas redes` ou `publicar lote nas redes`, a não ser que a pessoa dona do canal
  diga essa frase na mensagem atual.
- Nunca chame a API do YouTube, do Instagram ou do TikTok direto: só as ordens da CLI do projeto.
- Nunca mude visibilidade, apague vídeos, mexa em comentários, banner ou trailer.
- Senhas, tokens e chaves nunca passam pelo chat nem vão para arquivos do projeto.
- Não faça commit nem push.

Uso esperado do Gemini neste projeto (spec 017): conferir capas (o óculos de visão noturna está
igual à ficha `nvg` de `config/knowledge/thumbnail_universe.yaml`? a cabeça está nivelada?) e
ajudar em texto. A imagem fotorrealista grátis é feita pelo dono no app do Gemini, a partir do
prompt que o sistema grava em `storage/cover_inbox/<video_id>/`.
