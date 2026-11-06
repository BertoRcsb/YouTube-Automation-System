# Event taxonomy and rubric

Use this reference when marking, ranking, accepting, rejecting, or purposefully recording an event.

## Accepted categories

- explosion or destruction;
- ambush, kill, or near-death;
- funny failure with a visible consequence;
- difficult skill with risk and resolution;
- demonstrated micro-tip;
- controlled comparison or test;
- tactical coordination that immediately produces a consequence.

Static aim, walking, observation, generic dialogue, menus, waiting, and shots without a legible result are rejects. Music, title, effects, transcript, or manual booleans cannot turn them into candidates.

## VisualBeat v2

Every candidate contains four source-backed beats:

- `hook`: the event begins, no later than 1.5 seconds after the cut starts;
- `escalation`: risk, contrast, or difficulty increases;
- `climax`: the decisive action is visible;
- `payoff`: the consequence is visually legible.

Each beat records type, source timestamp, observed description, frame path, frame SHA-256, source path, and source SHA-256. Missing files, mismatched hashes, duplicate beats, or beats outside the candidate make it ineligible.

## EventRubric v2

Score each dimension from 0 to 5: clarity, hook strength, risk, progression, payoff, and final legibility. Compute the total; do not accept a declared total that differs from the sum.

Approval requires all of:

- total at least 24/30;
- clarity at least 4;
- payoff at least 4;
- final legibility at least 4;
- event begins by 1.5 seconds;
- no purposeless wait longer than 2 seconds;
- all four visual beats and hashes are valid;
- no rejection reason remains.

Descriptive booleans such as `enemy_visible`, `threat`, and `payoff` may remain for search and compatibility, but never contribute enough to eligibility by themselves.

## Fallback recording

If no live candidate passes, create one `RecordingBrief` for a 15-30 second PS5 recording outside the live. It must specify objective, setup, shots for the four beats, optional factual text, expected payoff, and capture/QC checklist. Do not lower the threshold to meet a quota; the target is at least one Short per cycle, not per live.
