# Quickstart 002

```bash
# Antes da live (local; não escreve nada)
.venv/bin/python -m src.interfaces.cli.main daily 'preparar a live' --cenario "Guerra urbana em Manhattan, Nova York. Objetivo: tomar o porto com o esquadrão J4CKASS."

# Com a live no ar (aplica o pacote com readback)
.venv/bin/python -m src.interfaces.cli.main daily 'live ativa'

# Depois da live: conferir sem publicar
.venv/bin/python -m src.interfaces.cli.main daily 'live finalizada' --no-publish --trecho 01:12:30-01:13:20 --trecho 02:05:00-02:05:45

# Publicar tudo agendado (Shorts 12h/20h, editado D+1 17h, gameplay D+2 17h)
.venv/bin/python -m src.interfaces.cli.main daily 'live finalizada'

# Vídeo enviado à mão
.venv/bin/python -m src.interfaces.cli.main daily 'otimização máxima do vídeo https://youtu.be/<id>'
```

Arquivos para Instagram e TikTok: `storage/live_sessions/<sessão>/social/`.

Validação: `make test lint typecheck`; `ffprobe` nos MP4 de `social/` e dos renders.
