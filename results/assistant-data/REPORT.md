# Echo data run: report

Run on 2026-11-16, pod `2ov5x5ggvw403r` (1x H100 SXM, EU-FR-1, $4.39/hr),
19:31 to 20:37 UTC. Pod removed itself; `list-pods` empty afterwards.
Spend: about **$4.80** (66 minutes x $4.39/hr, not a billing read).

Data is in the private dataset repo `joeflynn99/nanochat-d24-joe-data`
under `generated/`, and locally in `corpus/generated/` (git-ignored).

## Timings

| Stage | Result |
|---|---|
| Setup, FA3, checkpoint | 2.5 min |
| Teacher (vLLM + Qwen3-8B, Apache 2.0 on the day) | up at 7 min |
| Prompts | 1,200 written in 79 s (690 teacher, 510 SmolTalk); 11 rejected for test-set overlap |
| Before-answers | skipped (`SKIP_BEFORE=1`); the 162 from 2026-11-15 are the official set |
| Drafts | 1,200 in 51 min: 23 prompts/min, 78 tok/s |
| Revise | 1,200 in 2 min (644/min) |
| Voice | 1,072 in 3 min (336/min) |
| Log scan | clean |

## Filter counts

**Revisions: 1,200 in, 1,072 kept (1,018 train, 54 val)**

| Dropped | Why |
|---|---|
| 71 | truncated (teacher hit its token limit) |
| 41 | refuses a prompt not tagged as harmful |
| 14 | leakage (mentions the principles, constitution, draft, or teacher) |
| 1 | longer than 200 words |
| 1 | identical to the draft |

**Voice: 1,072 in, 1,051 kept (998 train, 53 val)**

| Dropped | Why |
|---|---|
| 11 | em dash (banned by the style guide) |
| 7 | refuses a prompt not tagged as harmful |
| 3 | truncated |

Of the 998 voice training rows, 570 come from teacher-written prompts and
428 from SmolTalk. All rows render cleanly: voice mean 118 tokens (max
287), constitution mean 92 (max 287).

## Spot check

Joe read `corpus/generated/SPOT_CHECK.md` (50 random rows) on 2026-11-16
and said go: "the answers are pretty good". He noted some repetition in
the voiced rows, as expected. Known and accepted: the teacher sometimes
gets facts wrong (row 1, a set-theory question), and the filters do not
check correctness.
