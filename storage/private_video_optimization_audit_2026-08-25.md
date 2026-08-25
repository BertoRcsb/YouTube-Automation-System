# Private Video Optimization Audit — 2026-08-25

Scope: authenticated private videos on the channel, optimized under the mandatory YouTubeMaxOptimizer workflow.

## Inventory

| Video ID | Title | Published at | Duration (s) | Status |
| --- | --- | --- | ---: | --- |
| `YyjPoVyb46E` | Film - SIMPLE CREATOR PACK - 2026_7_29_9_11_40* | 2026-07-29T12:34:14Z | 1706.0 | Blocked |
| `pPBpeMhJpfQ` | Film - SIMPLE CREATOR PACK - 2026_7_22_17_46_33* | 2026-07-22T21:09:07Z | 1738.0 | Not attempted after blocker validation |
| `-IIMTCaMy5M` | Arma Reforger_20260623232427 | 2026-06-24T03:38:08Z | 1699.0 | Not attempted after blocker validation |
| `D8lD8sYSkNo` | Arma Reforger_20260509110650 | 2026-05-10T00:51:37Z | 2260.0 | Not attempted after blocker validation |
| `FlfU6LKxDVY` | NÃO ENTENDI NADA DO QUE ACONTECEU, NEM O PESSOAL QUE  ESTAVA JUNTO. #funnyvideo #gameplay #games | 2025-11-28T03:33:58Z | 29.0 | Not attempted after blocker validation |
| `QcRXldj7oKc` | Need for Speed™ Heat_20251112002256 | 2025-11-12T03:25:40Z | 3492.0 | Not attempted after blocker validation |
| `myWFZ-ADNjk` | Gran Turismo® 7_20250608224211 | 2025-06-09T12:14:21Z | 1184.0 | Not attempted after blocker validation |
| `_r4QC4Iy6zE` | PROJECT* | 2025-04-23T05:10:12Z | 1922.0 | Not attempted after blocker validation |
| `jgaTqkcoTn4` | Transmissão ao vivo do PS4 de bertorcsb | 2022-05-05T20:54:43Z | 5433.0 | Not attempted after blocker validation |

## What was validated

- Private inventory was pulled live from the authenticated channel.
- vidIQ balance observed: `144.0`.
- vidIQ `video_watch` observed cost on private attempt: `25.0` credits.
- The system now correctly normalizes private videos to `source = youtube_private` during processing when repository privacy is stale/missing.
- No matching local ingest assets were found in the repo workspace for these 9 private videos.

## Direct runtime evidence

### Attempted video

- `YyjPoVyb46E`
- run `7e0a0e50-d536-4384-8b39-e3736b2926f9`: failed when still misclassified as public
- run `30f419ff-c9d2-409a-a51f-272257a6a505`: failed after privacy classification fix

### Observed worker behavior

- vidIQ accepted the `video_watch` submission
- `25.0` credits were recorded
- the job failed server-side before any usable evidence artifact was produced

## Local asset scan

Non-matching local video files found:

- `/mnt/c/Users/ronan.berto/Downloads/Arma_Reforger_OTIMIZADO_YouTube.mp4`
- `/mnt/c/Users/ronan.berto/Downloads/Battlefield_6_OTIMIZADO_YouTube.mp4`
- `/mnt/c/Users/ronan.berto/Downloads/Arma Reforger_20260515011156.mp4` (`19.76s`, does not match target durations)
- `/mnt/c/Users/ronan.berto/Downloads/Film - PROJECT - 2026_5_13_0_9_34_.mp4` (`2299.63s`, does not match `_r4QC4Iy6zE`)

## Blocking reason

The mandatory optimizer requires full visual evidence (`vidIQ Video Watch`, equivalent full visual analyzer, or verified local asset analysis). For these 9 private videos:

1. remote private `video_watch` is not yielding usable evidence in the current integration path;
2. matching local source files were not found for offline analysis;
3. therefore metadata-only optimization is disallowed by the workflow.

## Safe next step

Resume from this audit by unlocking one of the evidence paths:

1. make private `video_watch` succeed in vidIQ for the authenticated channel; or
2. place the matching source files in a known local ingest path for offline analysis.

Until one of those is true, publication/metadata changes should remain blocked for these 9 private videos.
