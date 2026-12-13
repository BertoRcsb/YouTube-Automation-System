# Handoff da spec 003: melhorias do pós-live (sem dados de vídeos)

Cada execução é nova: nenhum vídeo, ID ou texto de SEO fica guardado aqui. Só o que mudou no sistema.

## Melhorias aplicadas (todas com teste)
- `daily preparar os cortes --corte A-B[,C-D]` e `preparar a gameplay --gameplay ...`: montagens de intervalos escolhidos (cortes 4–15 min, gameplay 20–25 min).
- `--reabrir`: reabre sessão publicada/limpa só para novos derivados.
- Cache da análise com chave estável (só jogo, plataforma e whisper): editar contexto não retranscreve a live.
- Retry de rede/OAuth só para erro de transporte; token rejeitado falha na hora.
- Retomada automática única de candidato `PENDENTE/PENDING`, no mesmo ID.
- VOD: `YtDlpDownloader.verify_decodable` (quadros em 5 pontos) e `--keep-video`. O 1º download, 4 min após o fim da live, veio truncado.
- Título provisório centralizado (`is_provisional_title`); mensagem explícita quando a API não aplica capa a Short.
- `scripts/apply_editorial_review.py`: aplica título, descrição, tags e capítulos revisados por candidato.
- Testes herdados corrigidos (gates legados, mocks de ffmpeg, `sys.modules` vazando).

## Lições
- Renders morrem se o WSL fechar; reexecutar o mesmo comando reaproveita o que está íntegro (artefato com hash divergente do manifesto é apagado à mão).
- Capa derivada precisa da arte da live; se o cache temporário sumiu, baixar a miniatura oficial da live e aplicar o selo.
- `YTDLP_COOKIES` no `.env` aponta para um perfil do Windows; conferir que a conta é a pessoal do canal.
- Capa de Short não é aplicada pela API.
