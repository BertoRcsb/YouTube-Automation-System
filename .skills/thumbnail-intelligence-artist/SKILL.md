---
name: thumbnail-intelligence-artist
description: Research-first workflow for YouTube thumbnail intelligence, packaging, and SEO strategy for gaming videos. Use when the task needs competitive thumbnail research, bilingual benchmarking, visual deconstruction, concept scoring, or prompt generation for a real video. Do not generate a thumbnail before the research receipt is complete.
---

# Thumbnail Intelligence Artist

Use this skill only after the video content is known. The thumbnail is the last step, not the starting point.

## Core Rules

- Start with evidence from the actual video, channel history, and current competitors.
- Benchmark in PT-BR and EN when the market allows it.
- Do not copy a competitor thumbnail or title structure verbatim.
- Do not invent performance claims, trends, or CTR assumptions.
- If evidence is insufficient, stop and report `RESEARCH_INSUFFICIENT`.

## Required Flow

1. Identify the real video subject and audience intent.
2. Collect competitor references and historical outliers.
3. Deconstruct thumbnails visually.
4. Detect saturation patterns and opportunities.
5. Produce three internal concepts.
6. Score the concepts.
7. Check fidelity, mobile readability, and title pairing.
8. Only then generate or refine the thumbnail asset.

## Research Receipt

Before image generation, produce a structured receipt with:

- niche
- game
- platform
- video subject
- research date
- queries used
- references total
- recent references
- outliers
- competitor channels
- dominant visual patterns
- saturated patterns
- emerging patterns
- audience intent
- primary keyword
- secondary keywords
- chosen archetype
- chosen concept
- concept score
- fidelity check
- mobile check
- vidIQ status

If the receipt is missing, image generation is denied.

## Visual Constraints

- Prefer real frames when they are strong enough.
- If the thumbnail uses generated art, it must still match the actual video.
- Keep the composition legible on mobile.
- Reserve breathing room for short text only when text is actually needed.
- Avoid generic military poster clichés unless the research supports them.

## Output Expectations

Return the research summary, the three candidate concepts, the winner, and the final prompt or composition brief. Keep the reasoning tied to evidence.

