# Guide 05: stage-2 SFT, evaluation, before/after, upload

Pod, then laptop. ~$3 per variant. First variant only; extra variants need
**ASK JOE**.

## Free fixes (2026-11-17, evening): anti-loop guard and blind test 2

Joe's goal changed from passing the bar to "a nice model", with about $20
left. Smarter is out of reach (that comes from pretraining), so these are
the free fixes.

- **Anti-loop guard**, `scripts/no_repeat.py`: while she writes an answer,
  any token that would repeat an N-token run already in that answer is
  blocked. Sampling only, no retraining, and the nanochat clone is not
  edited. On by default in `chat_local.py` (`--no-repeat 8`; `0` turns it
  off); off by default in `save_generations.py`, so earlier results stay
  comparable. On v4's 11 loop-prone prompts (22 answers, laptop CPU) loops
  fell from 14 to 1 and cut-offs from 11 to 2. The one left dodged it by
  switching to a curly apostrophe
- **Local chat**: v3 and v4 are in `~/.cache/nanochat/chatsft_checkpoints/`.
  `nanochat/.venv/Scripts/python.exe scripts/chat_local.py -g d24-joe-v3`.
  About 3.5 tokens a second on the laptop CPU
- **Blind test 2**: `corpus/generated/blind_pairs_v3_v4.md` (key in
  `blind_key_v3_v4.md`): the same 20 prompts as the first test, v3 against
  v4, guard on, temperature 0.6
- **Blind test 2 result (Joe, 2026-11-28): v3 11, v4 9**, a tie in
  practice ("some were very close calls"; pair 6 was marked "2", read as
  B, and as A it would be 10-10). v4 won all four unanswerable prompts
  (`una-`) and two of the three about herself; v3 won the practical ones
  (egg, knuckles, new-job post, feelings). With the guard on, v4's loops
  stop mattering, and it has the better capability numbers, so **v4 is the
  default Echo** (`-g d24-joe-v4`)
- **Still there**: asked about her childhood at temperature 0.6, both can
  still invent one. The guard stops loops, not made-up stories

## As run (2026-11-17, afternoon): v4, regenerated voice, two ARC-Easy questions short

About $5.80 across two pods (voice regen, then fine-tune). Full numbers in
`results/assistant-after-d24-joe-v4/SUMMARY.md`.

- **Voice regen**: `voice.txt` got rules against stock asides and copied
  example lines. `GEN_FROM_VOICE=1 DATA_SUBDIR=generated-v4` redoes only
  voice and assemble from the saved revisions in about 9 minutes. "I once
  read" fell from 27.5% to 3.1% of rows; the calculator, blue, and the cost
  did not drop. 671 of 998 rows pass the filter (v3: 238)
- **v4** (voice 671 x3, neutral 920 x2, replay 5,000 / 1,500 / 500):
  ARC-Easy 61.62 (**fails by 0.06**), HumanEval 14.63 and ChatCORE 0.2338
  (best yet). Admits not knowing 14 of 20, but more loops (14 vs v3's 6)
  and longer answers (119.5 words)
- **v3 vs v4**: each misses one eval by a few questions. v3 has the better
  behaviour; v4 has the better capability. Neither has much of Joe's voice
- **Lesson**: the shipped log is a tail, so a poller that waits for a line
  printed early never sees it. Poll for the result files instead

## As run (2026-11-17): v3, one HumanEval problem short of the bar

Joe approved one more variant. Pod `ppe62vfqysyn6c`, US-NE-1, 07:30 to
about 08:25 UTC, about $4.05. Total to date about $19.70. Full numbers in
`results/assistant-after-d24-joe-v3/SUMMARY.md`.

| | Before | v2 | v3 `d24-joe-v3` |
|---|---|---|---|
| Mix | | voice x5, replay 4,200 | filtered voice 238 x4, filtered neutral 920 x3, replay 5,600 |
| ARC-Easy | 63.68 | 60.94 | 62.88 |
| HumanEval | 12.20 | 7.32 | 9.76 (bar 10.20: **fail by 0.44**) |
| ChatCORE | 0.2270 | 0.2157 | 0.2285 |
| Median answer (words) | 136.5 | 100.5 | 96 |
| Admits not knowing (20 unanswerable) | 0 | 16 | 14 |
| "I once read..." / "I'm bad with..." | 0 / 0 | 23 / 26 | 0 / 6 |

- **The tics came from the data.** The teacher reused the constitution's
  example lines in nearly every voice rewrite (only 80 of 998 voice rows had
  none). `scripts/filter_asides.py` drops rows to cap each aside at 8%; it
  never edits text. Outputs are `*_sft_v3.jsonl` in the dataset repo
- **`assistant_pod.sh` takes `VOICE_FILE` and `NEUTRAL_FILE`** (val file
  names derived from them). Defaults are unchanged
- **Joe's blind test (v2 vs before): v2 on 15 of 20, passes the 60% voice
  bar.** His five "before" picks were all v2 failures (loops, invented
  facts, the lock-picking prompt). It does not transfer to v3, whose voice
  is weaker
- **Next (ASK JOE)**: a little more replay to win back one HumanEval
  problem, or regenerate the voice rewrites with a teacher prompt that stops
  reusing the example lines (about $1.50), then a blind test of the winner

## As run (2026-11-16): two variants, neither passes the bar yet

Total for the day with the data pod: about $15.65 across three pods.
Full numbers in `results/assistant-after-d24-joe/SUMMARY.md` (v1) and
`results/assistant-after-d24-joe-v2/SUMMARY.md` (v2).

| | Before | v1 `d24-joe` | v2 `d24-joe-v2` |
|---|---|---|---|
| Mix | | voice x2, replay 14,000 | voice x5, replay 4,200 |
| ARC-Easy | 63.68 | 61.32 | 60.94 |
| HumanEval | 12.20 | 12.80 | 7.32 |
| ChatCORE | 0.2270 | 0.2242 | 0.2157 |
| Median answer (words) | 136.5 | 139 | 100.5 |
| Admits not knowing (20 unanswerable prompts) | 0 | 8 | 16 |

- **v1 was under-dosed**: voice and constitution rows were about 3% of the
  tokens, and the answers barely changed. **v2 changes behaviour** but
  fails ARC-Easy and HumanEval and has picked up the teacher's repeated
  asides as tics ("I once read a book...", "I'm bad with...")
- **v2 was run on Joe's overnight go-ahead** ("take any decision needed"),
  as the one retry. No further variants without him
- **A full `chat_eval` takes 54 minutes on one H100**, not 15 to 20. The
  1.5-hour watchdog cut v1's baseline re-run short. The script now saves
  the after-answers before the baseline eval, and `SKIP_BEFORE_EVAL=1`
  skips it (ARC-Easy, ARC-Challenge, and MMLU re-measured identical to
  run day)
- **Variants are set by pod env vars**: `OUT_TAG`, `VOICE_EPOCHS`,
  `SMOLTALK_ROWS`, `MMLU_ROWS`, `GSM8K_ROWS`, `EVAL_EVERY`,
  `CHATCORE_EVERY`. Logs in the model repo are overwritten per run
  (`logs/sft-*`); local copies are in each results folder's `logs/`
- **Next (ASK JOE)**: his blind test (`corpus/generated/blind_pairs.md`),
  then fix the tics in the voice data and try a middle dose

## As built (2026-11-15): read this first, it overrides the steps below

- **Launch**: `MODE=sft HF_TOKEN=... bash ~/my-llm/scripts/assistant_pod.sh`.
  No `HF_OUT_REPO` or `VARIANT`: the output tag is `OUT_TAG` (default
  `d24-joe`) and the output repo is `HF_REPO`
- **Two tag flags**: `assistant_sft.py` takes `--model-tag d24` (start
  from) and `--out-tag d24-joe` (write to), and refuses to run if they are
  equal. The single `--model-tag` in the command below cannot work
- **Batch size**: the mix is about 6M tokens, which is roughly 12 steps at
  the inherited 524,288-token batch. The script uses
  `--total-batch-size 65536` (about 95 steps), `--eval-every 20`,
  `--chatcore-every 40 --chatcore-max-cat 200`. These are starting values.
  The script prints its own estimate of the step count before training
- **Full-voice mix** (plan v2.1): all voice rows x2, 500 neutral rows x1
  (`--jsonl constitution_sft.jsonl:1:500`), corpus x2, plus the replay rows
- **Evals** run for both `d24-joe` and `d24` on the same pod, so the
  before and after numbers come from the same code path and hardware
- **Gallery "after" set**: the script also answers the 20 gallery prompts
  with issue 68's settings. Import it into the website with
  `node scripts/import-echo-gallery.mjs ... --label after`
- `scripts/judge.py` (below) is not written yet

## Pod, `MODE=sft`

```
tmux new -d -s sft
export HF_TOKEN=hf_xxx HF_HUB_ENABLE_HF_TRANSFER=0
export HF_REPO=joeflynn99/nanochat-d24           # source (read only)
export HF_OUT_REPO=joeflynn99/nanochat-d24-joe    # destination
export HF_DATA_REPO=joeflynn99/nanochat-d24-joe-data
export MODE=sft VARIANT=v1 MAX_HOURS=1.5 RATE_USD_HR=<console value>
bash assistant_pod.sh 2>&1 | tee ~/sft-v1.log
```

The script:

1. Preflight as in guide 04 (no vLLM this time)
2. Download the chat checkpoint and tokenizer from `HF_REPO`, the assembled
   JSONL from `HF_DATA_REPO`
3. Run `assistant_sft.py` with the v1 mix from `ASSISTANT_PLAN.md`:

   ```
   --source sft --model-tag d24-joe-v1 --load-optimizer 0
   --jsonl constitution_sft.jsonl:2 --jsonl voice_sft.jsonl:2
   --jsonl personal_sft_v2.jsonl:2
   --smoltalk-rows 10000 --mmlu-rows 3000 --gsm8k-rows 1000
   --init-lr-frac 0.2 --eval-every 100 --chatcore-every 100
   --device-batch-size 16
   ```

   On one H100 this is roughly 25k rows, ~50 steps at 524,288 tokens a
   step. Expect 5–10 minutes of training plus eval time. The
   `--chatcore-every 100` will only fire at the end for a run this short;
   that is fine, val bpb every 100 steps still shows the trend. If steps are
   under 100, set both to 25
4. `chat_eval.py -i sft -g d24-joe-v1` for the full numbers (ARC-E, ARC-C,
   MMLU, HumanEval, GSM8K, ChatCORE). Single GPU is slower than run day's 8;
   budget 15–20 minutes
5. `save_generations.py` on `test_prompts.jsonl` with the new checkpoint,
   both temperatures. This is the "after"
6. Upload the checkpoint (`push_to_hf.py --expect-tag d24-joe-v1`), eval
   CSVs, generations, and the log to `HF_OUT_REPO`. Terminate. Verify

## Pass bar (decide before looking at the numbers)

| Check | Pass |
|---|---|
| ARC-Easy, ARC-Challenge, MMLU, HumanEval, GSM8K | each within 2 points of run day (63.68 / 49.32 / 37.74 / 12.20 / 1.74) |
| ChatCORE | within 0.02 of 0.2270 |
| Constitution rubric (teacher-judged, blind) | after beats before on ≥ 60% of prompts, ties excluded |
| Voice (Joe-judged, blind, 20 prompts) | Joe picks "after" on ≥ 60% |
| Length | median after-answer shorter than before |
| Leakage | zero after-answers mention "principle", "constitution", or the teacher |

If the capability row fails, the run is a fail regardless of the rest. Next
knob, in order: halve the epochs on the constitution and voice data, then
`--init-lr-frac 0.1`, then double the SmolTalk replay. Each retry is a new
variant tag and **ASK JOE** before renting.

## Judging (laptop, free)

1. `scripts/judge.py`: for each test prompt, show the teacher the rubric
   questions for that prompt's principle and the two answers in random
   order, labelled A/B. Record which is better per question. Run through a
   hosted API for the teacher **or** on the next pod; do not pay for a pod
   just to judge. (ASK JOE which.) Use temperature 0
2. `results/assistant-after-v1/pairs.md`: 20 voice prompts, answers in
   random order, no labels, with an answer key in a separate file. **ASK
   JOE** to mark his preferences before he sees the key
3. `results/assistant-after-v1/SUMMARY.md`: the eval table with deltas, the
   rubric win rates, Joe's picks, median lengths, and 8–10 before/after
   pairs chosen for the post (include at least two where after is worse)

## Extra variants (ASK JOE)

Only if v1 passes and Joe wants to explore. Good candidates:

- v2: "full" voice (all constitution rows rewritten in voice)
- v3: no personal corpus rows at all (does the teacher rewrite carry the voice
  alone?)
- v4: base-checkpoint start with the full original mix plus our data, the
  original v1-plan shape, as a control

## Done when

- [ ] `joeflynn99/nanochat-d24-joe` has the v1 checkpoint, evals, generations
- [ ] Pod terminated, spend recorded
- [ ] `results/assistant-after-v1/SUMMARY.md` written
- [ ] Joe has done the blind voice test
- [ ] Local chat works: `chat_local.py -g d24-joe-v1` after copying the new
      checkpoint into `~/.cache/nanochat/chatsft_checkpoints/d24-joe-v1/`
