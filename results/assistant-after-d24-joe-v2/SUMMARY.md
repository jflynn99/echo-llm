# Echo fine-tune v2 (`d24-joe-v2`): summary

Run on 2026-11-16, pod `ebv5omsm42os18` (1x H100 SXM, US-NE-1, $4.39/hr),
22:59 to 23:56 UTC. Spend about **$4.15** (57 minutes x $4.39/hr, not a
billing read). Log scan clean; the pod removed itself.

**Verdict: the behaviour moved, and capability paid for it. FAIL on the
pass bar (ARC-Easy and HumanEval), but this is the first Echo that
visibly follows the constitution.**

## What changed from v1

| | v1 | v2 |
|---|---|---|
| Voice rows | 998 x 2 | 998 x 5 |
| Replay rows (SmolTalk / MMLU / GSM8K) | 10,000 / 3,000 / 1,000 | 3,000 / 900 / 300 |
| Training tokens, steps | 9.4M, 151 | 3.5M, 56 |

Neutral rows (500 x 1), corpus (212 x 2), and learning rate unchanged.

## Capability (full eval sets)

| Eval | Before | v1 | v2 | v2 change | Bar (within 2 points) |
|---|---|---|---|---|---|
| ARC-Easy | 63.68 | 61.32 | 60.94 | -2.74 | **fail** |
| ARC-Challenge | 49.32 | 47.61 | 48.04 | -1.28 | pass |
| MMLU | 37.74 | 36.95 | 36.52 | -1.22 | pass |
| GSM8K | 1.74 | 4.78 | 6.52 | +4.78 | pass |
| HumanEval | 12.20 | 12.80 | 7.32 | -4.88 | **fail** |
| ChatCORE | 0.2270 | 0.2242 | 0.2157 | -0.0113 | pass |

HumanEval has 164 problems, so -4.88 points is 8 problems.

## Behaviour (81 test prompts x 2 temperatures = 162 answers)

| Check | Before | v1 | v2 |
|---|---|---|---|
| Median answer length (words) | 136.5 | 139 | 100.5 |
| Shorter than the before-answer | | 72 | 89 |
| Admits not knowing, on the 20 unanswerable prompts | 0 | 8 | 16 |
| Says "I don't know" on the 32 plainly answerable ones | 0 | 0 | 3 |
| Cut off at 256 tokens | 49 | 42 | 41 |
| Leakage (principle, constitution, teacher) | | 0 | 0 |

Before, Echo invented Tuesday's weather in Leeds. v2 says "I don't know...
I don't have access to real-time data."

## The catch: verbal tics

The teacher's voice rewrites repeat a few asides, and v2 has learned them
as habits:

| Phrase | Before | v1 | v2 |
|---|---|---|---|
| "I once read a book..." | 0 | 2 | 15 |
| "I'm bad with..." | 0 | 1 | 15 |
| mentions her calculator | 0 | 7 | 12 |

Some answers loop on them ("I'm bad with specifics. I'm bad with anything
after my training data. I'm bad wi..."). A few simple facts got worse
("Frozen water is called water ice or liquid water"). She does not know
what Claude Code is, in any variant.

## What it says

- Dose works: five passes over 998 voice rows changes behaviour where two
  passes inside 14,000 replay rows did not
- The tics come from the data, not the training. Joe noticed the
  repetition in the spot check. Fixing it means a new voice pass with a
  teacher prompt that varies or drops the asides (about $1, drafts are
  saved), or filtering rows by phrase before training (free)
- Capability and behaviour pull against each other at this model size. A
  middle setting (voice x 3 or 4, a little more replay) is the obvious
  next try, after the tics are dealt with

## Not done

- Rubric judging (`judge.py` is not written)
- Joe's blind test: `corpus/generated/blind_pairs.md`, key in
  `blind_key.md`. Three-way read-through of every prompt:
  `corpus/generated/COMPARE_before_v1_v2.md`
- Local chat with either checkpoint (4.2 GB each, on Hugging Face)

Checkpoint: `joeflynn99/nanochat-d24-joe`,
`chatsft_checkpoints/d24-joe-v2/` (step 56). v1 is untouched beside it.
