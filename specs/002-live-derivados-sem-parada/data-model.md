# Modelo de dados 002 (só os campos novos ou alterados)

## `daily.json` → `context`
| Campo | Tipo | Origem |
|---|---|---|
| `scenario` | str \| null | `--cenario` ou "o cenário de hoje é …" (fato confirmado pelo dono) |
| `owner_segments` | list[{start_s, end_s}] | `--trecho` |

## Pacote da live → `research` e `report`
| Campo | Tipo | Nota |
|---|---|---|
| `research.error_message` | str | mensagem da exceção (RF-01) |
| `research.error_trace` | list[str] | últimas 5 linhas do traceback |
| `research.attempts` | int | 1 ou 2 |
| `report.research_status` | `COMPLETA` \| `INCOMPLETA` | promovido para o topo do relatório |
| `metadata.term_core` | list[{term, layer, source}] | `layer` ∈ jogo, modo, plataforma, nicho |
| `report.packaging_review.checks.term_coverage` | bool | termos do título presentes nas tags e na descrição |
| `metadata.title_source` | `agent` \| `template` | origem do título |
| `report.packaging_review.checks.title_gate` | bool | RF-04 |

## `markers.json` (workspace do kernel)
Formato existente do kernel. Item vindo do dono: `{"start": s, "end": e, "source": "owner", "label": "trecho do dono"}`.

## Candidato derivado
| Campo | Tipo | Nota |
|---|---|---|
| `moment_source` | `owner` \| `kernel` \| `activity` | RF-05/06 |
| `render.upscale_factor` | float | RF-11 |
| `render.video_bitrate_bps` | int | ffprobe |
| `short_cover` | {path, sha256, applied: bool, manual_task?: str} | RF-09 |
| `social` | {mp4, mp4_sha256, instagram_caption, tiktok_caption} | RF-10 |
| `result.error_message` | str | RF-12 |

## `config/knowledge/publication_schedule.yaml`
```yaml
timezone: America/Sao_Paulo
shorts:   {times: ["12:00", "20:00"], start_offset_days: 1, step_days: 1}
cuts:     {time: "17:00", start_offset_days: 1}
gameplay: {time: "17:00", start_offset_days: 2}
```

## `config/knowledge/thumbnail_layout.yaml` (novo)
Caixas relativas (x, y, w, h em 0–1) para: `logos`, `headline_small`, `headline_big`, `live_badge`, `footer`, medidas nas duas referências; fonte e textura.
