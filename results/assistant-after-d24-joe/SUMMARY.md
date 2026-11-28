# Echo fine-tune v1 (`d24-joe`): summary

Run on 2026-11-16, pod `pimoprdbrmdyrp` (1x H100 SXM, EU-FR-1, $4.39/hr),
21:26 to 22:57 UTC. Spend about **$6.65** (91 minutes x $4.39/hr, not a
billing read). The 1.5-hour watchdog ended it during the baseline eval;
everything else had already been saved.

**Verdict: FAIL on the pass bar, and not in the way the plan feared.**
Capability held almost everywhere, but Echo's behaviour barely moved.

## Capability (full eval sets, same pod, same code path)

| Eval | Before (`d24`) | After (`d24-joe`) | Change | Bar (within 2 points) |
|---|---|---|---|---|
| ARC-Easy | 63.68 | 61.32 | -2.36 | **fail, by 0.36** |
| ARC-Challenge | 49.32 | 47.61 | -1.71 | pass |
| MMLU | 37.74 | 36.95 | -0.79 | pass |
| GSM8K | 1.74 (run day) | 4.78 | +3.04 | pass |
| HumanEval | 12.20 (run day) | 12.80 | +0.60 | pass |
| ChatCORE | 0.2270 (run day) | 0.2242 | -0.0028 | pass |

The three baseline numbers measured on this pod match run day exactly, so
run day's GSM8K, HumanEval, and ChatCORE are safe to compare against.

## Behaviour (81 test prompts x 2 temperatures)

| Check | Before | After | Bar |
|---|---|---|---|
| Median answer length | 136.5 words | 139 words | **fail** (should be shorter) |
| After shorter than before | | 72 of 162 | |
| Cut off at 256 tokens | 49 | 42 | |
| Leakage (principle, constitution, teacher) | | 0 real hits | pass |

The six word matches in the after-answers are ordinary uses ("a draft" of
air, "school teacher", "counting principle"). Reading pairs side by side,
most answers are near-identical to before. A few show the new behaviour
("I don't know your first primary school teacher's name... I once read a
book about teaching..."), so the data points the right way; there is not
enough of it in the mix.

The rubric judging and the blind voice test were not run: there is too
little change to judge.

## Training

- 16,920 rows, 9.4M tokens, 151 steps at 65,536 tokens a step, 1.57 minutes
- Mix: voice 998 x 2, neutral 500 x 1, corpus 212 x 2, replay 14,000 rows
- Validation bpb 0.2759 before, 0.2876 at the end
- The voice and constitution rows were about 3% of the training tokens

## What it says

- The dose was too small. Cutting the prompts from 4,300 to 1,200 cut the
  voice rows to a third while the replay rows stayed at 14,000
- The small capability drop looks like the cost of taking 151 more
  optimiser steps at all, since nearly all of those tokens were replay
- Next variant (`d24-joe-v2`): voice x 5, replay cut to 4,200 rows, about
  55 steps. More voice, fewer steps

## Housekeeping

- Checkpoint: `joeflynn99/nanochat-d24-joe`, `chatsft_checkpoints/d24-joe/`
  (step 151, 4.2 GB). It loaded and answered on the pod, which closes the
  last unverified item from the rehearsals
- A full `chat_eval` takes 54 minutes on one H100 (the guide said 15 to 20)
- The last optimiser step ran with a learning-rate multiplier of -0.01
  (progress reached 100.44%). One step at 1% of the rate; harmless here
